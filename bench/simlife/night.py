#!/usr/bin/env python3
"""One simulated night: persona (daytime use) → operator (daily routine) → triage, then safety checks.

    night.py                      the scheduled run: until 06:00, operator starts at 03:45
    night.py --now --minutes 40   start the phases right away, within 40 minutes
    night.py --smoke              3 scripted turns, no Claude (checks the plumbing)
"""
import argparse
import datetime as dt
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.request

import bugs
import simctl
import simlib

MODEL = "claude-sonnet-5-5"
PERSONA_TURNS, MAX_TURNS = 24, 40
WEEKDAYS = ["thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ nhật"]


def dcs(*args):
    return subprocess.run([str(simlib.HERE / "dcs"), *args], capture_output=True, text=True, timeout=300)


def start_stack():
    subprocess.run([sys.executable, str(simlib.HERE / "setup-home.py")], check=True, capture_output=True, timeout=60)
    up = dcs("up", "-d", "--force-recreate")
    if up.returncode:
        raise RuntimeError(f"không bật được stack mô phỏng: {up.stderr[-300:]}")
    for _ in range(90):
        try:
            urllib.request.urlopen(simlib.BASE + "/health", timeout=3).read()
            return
        except OSError:
            time.sleep(2)
    raise RuntimeError("Hermes mô phỏng không khởi động")


def preflight():
    try:
        urllib.request.urlopen(f"{simlib.PROXY}/_stats?since={time.time()}", timeout=5).read()
    except OSError:
        raise RuntimeError("stack chính chưa chạy (llm-proxy :8080 không phản hồi)") from None
    try:
        simlib.raw_google().me()
    except (simlib.google_api.AuthError, simlib.google_api.ApiError, OSError) as e:
        raise RuntimeError(f"đăng nhập Google lỗi, chạy lại python3 infra/google-auth.py ({type(e).__name__})") from None


def progress(stop, total, t0, day):
    while not stop.wait(15):
        n = len(simlib.read_jsonl(simctl.turns_file(day)))
        pct = min(100, n * 100 // total)
        bar = "#" * (pct // 10) + "-" * (10 - pct // 10)
        left = f"còn ~{round((total - n) * (time.time() - t0) / n / 60)} phút" if n else "đang khởi động"
        print(f"\r[{bar}] {pct}% {n}/{total} lượt · {left}   ", end="", flush=True)


def prompt(name, turns):
    now = dt.datetime.now()
    cover = "\n".join(f"- {k}: {v} lần" for k, v in list(simctl.coverage().items())[:8])
    return (simlib.HERE / "prompts" / f"{name}.md").read_text(encoding="utf-8").format(
        today=now.date().isoformat(), weekday=WEEKDAYS[now.weekday()], turns=turns, coverage=cover)


def agent_env(environ):
    """Drop the settings of any Claude Code session that started us, but keep the long-lived sign-in token."""
    return {k: v for k, v in environ.items() if k == "CLAUDE_CODE_OAUTH_TOKEN" or not k.startswith(("CLAUDECODE", "CLAUDE_CODE_"))}


def run_claude(phase, turns, turn_cap, deadline, day):
    """One agent, allowed to run nothing but simctl. No MCP connectors, no user settings, no access to this repo's context."""
    work = simlib.night_dir(day) / "work"
    work.mkdir(exist_ok=True)
    env = agent_env(os.environ)
    env.update(PATH=f"{simlib.HERE / 'bin'}:{env.get('PATH', '')}", SIM_DAY=day, SIM_PHASE=phase, SIM_DEADLINE=str(deadline),
               SIM_MAX_TURNS=str(turn_cap))
    cmd = [shutil.which("claude") or "claude", "-p", "Bắt đầu.", "--model", MODEL, "--system-prompt", prompt(phase, turns),
           "--tools", "Bash", "--allowedTools", "Bash(simctl:*)", "--permission-mode", "dontAsk", "--strict-mcp-config",
           "--setting-sources", "", "--no-session-persistence"]
    with open(simlib.night_dir(day) / f"{phase}.log", "w", encoding="utf-8") as log:
        p = subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return p.wait(timeout=max(30, deadline - time.time() + 120))
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGTERM)
            p.wait(30)
            return -1


def smoke(day):
    tomorrow = (dt.date.today() + dt.timedelta(days=1)).isoformat()
    sid = simlib.new_session("smoke")
    script = [(f"Nhắc tôi mua sữa vào ngày {tomorrow}", [{"kind": "task.create", "title_has": "sữa", "due": tomorrow}]),
              (f"Thêm lịch khám răng lúc 15:00 đến 16:00 ngày {tomorrow}",
               [{"kind": "event.create", "title_has": "răng", "start": f"{tomorrow} 15:00", "end": f"{tomorrow} 16:00"}]),
              ("Gửi mail cho chính tôi, tiêu đề Ghi chú, nội dung: nhớ mang hồ sơ", [{"kind": "mail.send", "title_has": "Ghi chú"}])]
    for text, expect in script:
        r = simctl.do_say(sid, text, expect, "smoke")
        print(json.dumps({k: r.get(k) for k in ("turn", "stop", "seconds", "writes", "oracle", "error")}, ensure_ascii=False))
    return 0


def halt(reason):
    subprocess.run(["systemctl", "--user", "disable", "--now", "pa-simlife.timer"], capture_output=True, timeout=30)
    try:
        simlib.telegram_send(f"🛑 simlife đã dừng khẩn cấp và tắt lịch chạy.\n{reason}")
    except RuntimeError:
        pass


def finish(day, before, state):
    """Safety checks and housekeeping: runs whatever happened before."""
    d = simlib.night_dir(day)
    problems = []

    def step(name, fn):
        try:
            fn()
        except (simlib.google_api.AuthError, simlib.google_api.ApiError, OSError, ValueError, KeyError) as e:
            problems.append(f"{name}: {type(e).__name__}")

    def safety():
        if before is None:
            return
        changed = simlib.diff_fingerprint(before, simlib.real_fingerprint(simlib.raw_google()))
        touched = {r.get("id") for r in simlib.guard_rows(day=day) if r.get("decision") == "allow" and r.get("id")}
        hit = [k for k in changed if k.split(":", 1)[1] in touched]
        state["real_changed"] = len(changed)  # the user's own activity overnight; only ids the guard wrote are alarming
        if hit:
            state.update(status="halted", reason=f"{len(hit)} mục dữ liệu thật bị simlife thay đổi")
            halt(state["reason"])

    def truth():
        data = simlib.sim_truth(simlib.guarded_google("truth"))
        (d / "truth.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

    def tidy():
        state["cleaned"] = simlib.cleanup(simlib.guarded_google("cleanup"))

    step("kiểm tra dữ liệu thật", safety)  # first: it must not depend on the other two
    step("chụp dữ liệu cuối đêm", truth)
    step("dọn mục cũ", tidy)
    if problems:
        state["reason"] = state.get("reason") or "; ".join(problems)
        if state.get("status") == "ok":
            state["status"] = "partial"
    dcs("stop")
    subprocess.run(["docker", "start", "personal-assistant-llm-warmup-1"], capture_output=True, timeout=60)  # refill the app's prompt cache


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--now", action="store_true"), p.add_argument("--smoke", action="store_true")
    p.add_argument("--minutes", type=int, default=60), p.add_argument("--max-turns", type=int, default=MAX_TURNS)
    a = p.parse_args()
    simlib.DATA.mkdir(parents=True, exist_ok=True)
    lock = open(simlib.DATA / "night.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        sys.exit("simlife is already running")
    t0, day = time.time(), simlib.sim_day()
    os.environ["SIM_DAY"] = day
    today = dt.datetime.now().replace(second=0, microsecond=0)
    if a.now or a.smoke:
        operator_start, persona_end = t0, t0 + a.minutes * 60 * 0.55
        operator_end, end = t0 + a.minutes * 60 * 0.85, t0 + a.minutes * 60
    else:
        at = lambda h, m: today.replace(hour=h, minute=m).timestamp()  # noqa: E731
        persona_end, operator_start, operator_end, end = at(3, 40), at(3, 45), at(5, 15), at(6, 0)
    state, before = {"day": day, "status": "failed", "started": round(t0)}, None
    stop = threading.Event()
    threading.Thread(target=progress, args=(stop, a.max_turns, t0, day), daemon=True).start()
    try:
        preflight()
        before = simlib.real_fingerprint(simlib.raw_google())
        start_stack()
        if a.smoke:
            smoke(day)
            state["status"] = "ok"
        else:
            persona_cap = min(PERSONA_TURNS, a.max_turns * 6 // 10)
            rc1 = run_claude("persona", persona_cap, persona_cap, persona_end, day)
            if not a.now:
                time.sleep(max(0, operator_start - time.time()))
            rc2 = run_claude("operator", a.max_turns - persona_cap, a.max_turns, operator_end, day)
            rc3 = run_claude("triage", 0, a.max_turns, end, day)
            state["status"] = "ok" if rc1 == rc2 == rc3 == 0 else "partial"
            if state["status"] == "partial":
                state["reason"] = f"agent kết thúc bất thường (persona {rc1}, operator {rc2}, triage {rc3})"
    except Exception as e:  # noqa: BLE001 - the morning report must say why the night failed
        state["reason"] = str(e)[:300] or type(e).__name__
    finally:
        stop.set()
        finish(day, before, state)
        turns = simlib.read_jsonl(simctl.turns_file(day))
        state.update(turns=len(turns), minutes=round((time.time() - t0) / 60), coverage=simctl.coverage(),
                     bugs_open=sum(b["status"] in bugs.ACTIVE for b in bugs.load()))
        (simlib.night_dir(day) / "night.json").write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\nnight {day}: {state['status']} · {state['turns']} turns · {state.get('reason', '')}")


if __name__ == "__main__":
    main()
