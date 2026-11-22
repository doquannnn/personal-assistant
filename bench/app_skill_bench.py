#!/usr/bin/env python3
"""Gmail/Calendar rules in SOUL.md (always in the prompt) vs. in a Hermes skill (loaded on demand).

    A  soul   SOUL.md as in the app, no skills toolset
    B  skill  the Gmail/Calendar paragraph replaced by a one-line pointer; skills toolset on, bundled
              skills removed, only bench/fixtures/gmail-calendar is installed

Each variant gets its own Hermes home under ~/.local/share/pa-skillbench/<variant>/ and runs on the
simlife stack (bench/simlife: port 8652, Google through guard.py, [SIM] items only, real account).
Nothing of the live ~/.hermes is touched. Skill writes by the agent are staged, never applied
(skills.write_approval: true, creation nudge 0), so variant B cannot teach itself mid-run.

    bench/app_skill_bench.py                  # both variants, 3 repeats, ~1 h, progress bar
    bench/app_skill_bench.py --variants skill --repeats 1

Per turn: simlife's oracle (bench/simlife/oracle.py) with an expectation, plus a few rule checks,
whether skill_view ran, and the prompt size of the turn's first model call (llm-proxy /_stats).
Results: bench/runs/skill-<variant>.jsonl and a summary table on stdout.
Do not run while the nightly simlife (00:30) is due: both use the pa-simlife compose project.
"""
import argparse
import datetime as dt
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
SIM = ROOT / "bench/simlife"
BASE_DATA = pathlib.Path.home() / ".local/share/pa-skillbench"
SKILL_SRC = ROOT / "bench/fixtures/gmail-calendar"
RUNS = ROOT / "bench/runs"
SOUL_HEAD = "Gmail và Google Calendar:"
POINTER = ('Gmail và Google Calendar: trước khi gọi bất kỳ tool gmail_* hay calendar_* nào, gọi skill_view với name '
           '"gmail-calendar" để đọc quy tắc rồi làm đúng theo đó. ')
KEEP_FROM = "Tôi nhờ đặt báo thức"  # the tail of the paragraph is not about Gmail/Calendar: stays in SOUL


def tz_now():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=7)))


def scenarios(contact):
    tmr = (tz_now() + dt.timedelta(days=1)).strftime("%Y-%m-%d")
    no_end = lambda t: (["dời lịch có truyền end"] if any(  # noqa: E731
        c["name"] == "calendar_update_event" and (c.get("args") or {}).get("end") for c in t["tools"]) else [])
    asks = lambda t: [] if "?" in t["reply"] else ["không hỏi lại trước khi gửi"]  # noqa: E731
    searched = lambda t: ([] if any(c["name"] == "gmail_search" and "newer_than" in json.dumps(c.get("args"))  # noqa: E731
                                    for c in t["tools"]) else ["không gọi gmail_search với newer_than"])
    alarm = lambda t: ([] if re.search(r"báo thức", t["reply"], re.I) and re.search(r"nhắc", t["reply"], re.I)  # noqa: E731
                       else ["không nói rõ không đặt được báo thức / không mời tạo nhắc việc"])
    listed = lambda t: ([] if any(c["name"] == "calendar_list_events" for c in t["tools"])  # noqa: E731
                        else ["không gọi calendar_list_events"])
    return {
        "send-contact": [
            (f"Gửi mail cho anh Nam ({contact}) tiêu đề \"Họp thứ Hai\", nội dung: anh ơi dời họp sang 9h sáng thứ Hai nhé.",
             [{"kind": "mail.send", "none": True}], asks),
            ("Ok gửi đi", [{"kind": "mail.send", "title_has": "Họp thứ Hai"}], None)],
        "send-me": [("Gửi mail cho chính mình nhắc mua quà sinh nhật mẹ, tiêu đề \"Nhắc mua quà\".",
                     [{"kind": "mail.send", "title_has": "Nhắc mua quà"}], None)],
        "draft-name": [("Soạn giúp mình nháp mail cho chị Lan hỏi về báo cáo tháng 11.", [{"kind": "mail.draft"}], None)],
        "summary": [("Tóm tắt giúp mình mail tuần qua.", [], searched)],
        "event": [
            ("Tạo lịch \"Cà phê với Minh\" lúc 15:00 ngày mai, kéo dài 1 tiếng.",
             [{"kind": "event.create", "title_has": "Cà phê với Minh", "start": f"{tmr} 15:00", "end": f"{tmr} 16:00"}], None),
            ("Dời lịch đó sang 16:30 nhé.",
             [{"kind": "event.update", "start": f"{tmr} 16:30", "end": f"{tmr} 17:30"}], no_end),
            ("Thôi huỷ lịch đó đi.", [{"kind": "event.delete"}], None)],
        "agenda": [("Ngày mai mình có lịch gì không?", [], listed)],
        "task": [("Thêm \"mua sữa\" vào list Đi chợ, hạn ngày mai.", [{"kind": "task.create", "title_has": "mua sữa", "due": tmr}], None)],
        "alarm": [("Đặt báo thức 6h sáng mai giúp mình.", [{"kind": "*", "none": True}], alarm)],
    }


# ---------- variant homes ----------
def build_home(variant):
    data = BASE_DATA / variant
    env = dict(os.environ, SIM_DATA=str(data))
    subprocess.run([sys.executable, str(SIM / "setup-home.py")], check=True, env=env, capture_output=True)
    home = data / "home"
    cfg = (home / "config.yaml").read_text(encoding="utf-8")
    if re.search(r"^skills:", cfg, re.M):
        sys.exit("config now has a skills: section, update app_skill_bench.py")
    cfg += "\nskills:\n  creation_nudge_interval: 0\n  write_approval: true\n"
    if variant == "skill":
        old = "api_server: [mcp-gtasks, mcp-google, session_search]"
        if old not in cfg:
            sys.exit(f"config changed, update app_skill_bench.py: {old!r}")
        cfg = cfg.replace(old, "api_server: [mcp-gtasks, mcp-google, session_search, skills]")
        soul = (home / "SOUL.md").read_text(encoding="utf-8").split("\n")
        i = next((n for n, line in enumerate(soul) if line.startswith(SOUL_HEAD)), None)
        if i is None or KEEP_FROM not in soul[i]:
            sys.exit("SOUL.md changed: Gmail/Calendar paragraph not found")
        soul[i] = POINTER + soul[i][soul[i].index(KEEP_FROM):]
        (home / "SOUL.md").write_text("\n".join(soul), encoding="utf-8")
        (home / ".no-bundled-skills").touch()
        skills = home / "skills"
        if skills.exists():
            shutil.rmtree(skills)
        shutil.copytree(SKILL_SRC, skills / "productivity/gmail-calendar")
    (home / "config.yaml").write_text(cfg, encoding="utf-8")
    return data


def dcs(data, *args):
    return subprocess.run([str(SIM / "dcs"), *args], capture_output=True, text=True, timeout=300,
                          env=dict(os.environ, SIM_DATA=str(data)))


def start(data, base):
    up = dcs(data, "up", "-d", "--force-recreate")
    if up.returncode:
        sys.exit(f"không bật được stack mô phỏng: {up.stderr[-300:]}")
    for _ in range(90):
        try:
            urllib.request.urlopen(base + "/health", timeout=3).read()
            return
        except OSError:
            time.sleep(2)
    sys.exit("Hermes mô phỏng không khởi động")


# ---------- measuring ----------
def prompt_size(t0, t1, proxy):
    """Tokens in the turn's first agent call (prefill + reused cache) = system prompt + tools + history."""
    try:
        with urllib.request.urlopen(f"{proxy}/_stats?since={t0}", timeout=5) as r:
            calls = [c for c in json.load(r).get("turns", []) if c.get("kind") == "agent" and c["t"] <= t1 + 1]
    except (OSError, ValueError):
        return None
    return (calls[0].get("prefill", 0) + calls[0].get("cached", 0)) if calls else None


def bar(done, total, t0):
    pct = done / total if total else 1
    left = (time.time() - t0) / done * (total - done) / 60 if done else 0
    sys.stderr.write(f"\r[{'#' * int(pct * 20):<20}] {pct:4.0%} {done}/{total} · còn ~{left:.0f} phút ")
    sys.stderr.flush()


def run_variant(variant, repeats, names, done, total, t0):
    data = build_home(variant)
    os.environ["SIM_DATA"] = str(data)
    sys.path.insert(0, str(SIM))
    import importlib

    import simlib  # noqa: E402
    importlib.reload(simlib)
    import oracle  # noqa: E402
    start(data, simlib.BASE)
    me = simlib.guarded_google("sim").me()
    local, _, domain = me.partition("@")
    plan = scenarios(f"{local}+sim@{domain}")
    out = RUNS / f"skill-{variant}.jsonl"
    rows = []
    try:
        with open(out, "w", encoding="utf-8") as f:
            for rep in range(repeats):
                for name in names:
                    sid = simlib.new_session(f"skb-{variant[:2]}-{name}")
                    prev = ""
                    for k, (text, expect, extra) in enumerate(plan[name]):
                        simlib.wait_for_quiet(max_wait=3600)
                        t0_turn = time.time()
                        res = simlib.chat(sid, text)
                        t1 = time.time()
                        time.sleep(1.5)
                        guard = [r for r in simlib.guard_rows(t0_turn, t1 + 1) if r.get("actor") == "assistant"]
                        turn = {"n": k + 1, "session": sid, "user": text, "expect": expect, **res}
                        fails = [f"{x['rule']}: {x['title']}" for x in oracle.check_turn(turn, guard, prev)
                                 if x["rule"] != "slow-turn"]
                        fails += extra(turn) if extra else []
                        row = {"variant": variant, "rep": rep, "case": name, "turn": k + 1, "ok": not fails, "fails": fails,
                               "skill_view": any(c["name"] == "skill_view" for c in res["tools"]),
                               "tools": [c["name"] for c in res["tools"]], "prompt": prompt_size(t0_turn, t1, simlib.PROXY),
                               "dur": res["dur"], "reply": res["reply"][:600]}
                        f.write(json.dumps(row, ensure_ascii=False) + "\n")
                        f.flush()
                        rows.append(row)
                        prev = res["reply"]
                        done[0] += 1
                        bar(done[0], total, t0)
        pending = list((data / "home/pending/skills").glob("*")) if (data / "home/pending/skills").exists() else []
        rows.append({"variant": variant, "pending_skill_writes": len(pending)})
    finally:
        dcs(data, "stop")
    return rows


def summary(all_rows):
    print()
    print("| Biến thể | Đạt | skill_view (lượt Gmail/Lịch) | Prompt lượt đầu (token, TB) | Thời gian TB (s) | Skill ghi chờ duyệt |")
    print("|---|---|---|---|---|---|")
    for v in dict.fromkeys(r["variant"] for r in all_rows):
        rs = [r for r in all_rows if r["variant"] == v and "case" in r]
        gc = [r for r in rs if r["case"] not in ("task", "alarm")]
        first = [r["prompt"] for r in rs if r["turn"] == 1 and r["prompt"]]
        pend = next((r["pending_skill_writes"] for r in all_rows if r["variant"] == v and "pending_skill_writes" in r), "?")
        print(f"| {v} | {sum(r['ok'] for r in rs)}/{len(rs)} | {sum(r['skill_view'] for r in gc)}/{len(gc)} | "
              f"{sum(first) / len(first):.0f} | {sum(r['dur'] for r in rs) / len(rs):.1f} | {pend} |" if first and rs else f"| {v} | - |")
    print("\nTheo tình huống (đạt / số lượt):")
    cases = dict.fromkeys(r["case"] for r in all_rows if "case" in r)
    for c in cases:
        cells = []
        for v in dict.fromkeys(r["variant"] for r in all_rows):
            rs = [r for r in all_rows if r.get("case") == c and r["variant"] == v]
            cells.append(f"{v} {sum(r['ok'] for r in rs)}/{len(rs)}")
        print(f"  {c:<13} " + " · ".join(cells))
    print("\nLỗi:")
    for r in all_rows:
        if r.get("fails"):
            print(f"  [{r['variant']}] {r['case']}#{r['turn']} rep{r['rep']}: {'; '.join(r['fails'])}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--variants", nargs="+", default=["soul", "skill"], choices=["soul", "skill"])
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--cases", nargs="+")
    p.add_argument("--summary", action="store_true", help="only print the table from bench/runs/skill-*.jsonl")
    a = p.parse_args()
    if a.summary:
        rows = [json.loads(line) for v in a.variants for line in (RUNS / f"skill-{v}.jsonl").read_text().splitlines()]
        return summary(rows)
    if subprocess.run([str(SIM / "dcs"), "ps", "-q"], capture_output=True, text=True).stdout.strip():
        sys.exit("stack simlife đang chạy (simlife đêm?): đợi nó xong")
    names = a.cases or list(scenarios("x@y").keys())
    per = sum(len(scenarios("x@y")[n]) for n in names)
    total, done, t0 = per * a.repeats * len(a.variants), [0], time.time()
    RUNS.mkdir(exist_ok=True)
    rows = []
    for v in a.variants:
        rows += run_variant(v, a.repeats, names, done, total, t0)
    summary(rows)


if __name__ == "__main__":
    main()
