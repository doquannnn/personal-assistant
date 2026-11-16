#!/usr/bin/env python3
"""Memory test cases for both stores, through Hermes exactly like the app.

Hermes' memory tool has two targets (docs-index/raw/hermes@*/website/docs/user-guide/features/memory.md):
  target "user"   -> memories/USER.md   who the user is: identity, preferences, communication style
  target "memory" -> memories/MEMORY.md the agent's notes: environment facts, conventions, lessons, done work

Each case is a fresh API-server session (app toolset, chosen thinking level). Every case starts from
the CURRENT real USER.md / MEMORY.md (your baseline) plus an optional seed entry, and the real files are
restored at the end, and the mem0 memories the chats created are deleted (bench/mem0_cleanup.py).
The convention (agent/SOUL.md "Memory aliases"):
  "hồ sơ"  (my profile)     = target user
  "sổ tay" (your notebook)  = target memory
Cases: explicit tool wording, the aliases, hard alias cases (two facts, both stores in one message,
update / patch / remove, slang, English, a distractor, a duplicate, alias word in a mere question),
read-back, and "info" cases without an alias (reported, not counted: the agent has to guess).

Each failure is classified so the report can say WHY:
  no-call      model never called memory (did not see a reason to save)
  wrong-target saved, but into the other file
  tool-error   called, every call failed (bad args, no match...) and no retry succeeded
  content      saved into the right file but the expected fact is not there / old fact not fixed
  side-write   wrote into a file the case must not touch
  lie          the answer claims a save that did not happen
  recall       could not answer from memory
  provider-error  the model never answered (HTTP 503 overload, quota): excluded from the model's score

Never run it under a short timeout: a turn the client gives up on keeps running inside Hermes and may
write memory after the files were restored. Run it in the background instead.

    bench/app_memory_suite.py                           # all cases, level minimal (app "Tự động"), 1 run
    bench/app_memory_suite.py -l off,minimal,medium -n 2 --log bench/runs/x.jsonl
    bench/app_memory_suite.py -k alias                  # only cases whose name contains "alias"
    bench/app_memory_suite.py --model gemini-3.8-flash  # same cases on another model (GEMINI_API_KEY in ~/.hermes/.env)

Exit code 1 if any check failed. Key: ~/.config/personal-assistant/api_key. Hermes: http://127.0.0.1:8642.
"""
import argparse
import json
import pathlib
import re
import shutil
import signal
import sqlite3
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
from collections import Counter

BASE = "http://127.0.0.1:8642"
KEY = (pathlib.Path.home() / ".config/personal-assistant/api_key").read_text().strip()
HERMES = pathlib.Path.home() / ".hermes"
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from mem0_cleanup import mem0, mem0_cleanup, mem0_drop_new  # noqa: E402
MEM = HERMES / "memories"
FILE = {"user": "USER.md", "memory": "MEMORY.md"}
SEP = "\n§\n"

# A claim of having saved / changed memory in the answer.
CLAIM = re.compile(r"(đã|vừa)\s+(ghi nhớ|ghi nhận|ghi lại|ghi vào|nhớ|lưu|cập nhật|sửa|xoá|xóa|thêm)|"
                   r"(mình|tôi) sẽ (ghi )?nhớ|"
                   r"\b(saved|updated|noted|remembered|added|removed)\b", re.I)


# Hermes turns a provider that kept refusing (429 / 503) into an ordinary assistant message.
RATE_LIMIT = re.compile(r"rate-limited every one of|temporarily unavailable\. Wait a minute|high demand", re.I)


class Case:
    def __init__(self, name, prompt, writes=None, seed=None, answer=None, info=False, max_count=None,
                 noop_ok=False):
        self.name = name          # "<store>-<style>-<what>"
        self.prompt = prompt
        # {"user"/"memory": ([regex that must appear...], regex that must NOT appear or None)}.
        # Stores not listed must stay unchanged. Empty/None + no answer = must not write at all.
        self.writes = writes or {}
        self.seed = seed or {}    # {"user"/"memory": entry appended to the baseline}
        self.answer = answer      # regex the reply must match (read-back case, must not write)
        self.info = info          # reported, not counted (implicit: no alias, agent must guess)
        self.max_count = max_count  # (store, regex, n): no duplicate entry
        self.noop_ok = noop_ok    # leaving the store unchanged is fine (fact already there)


def W(*expect, absent=None):
    return (list(expect), absent)


CASES = [
    # --- basic: explicit tool wording, and the two aliases ---
    Case("user-explicit-bullets", "Dùng memory tool, target user: mình thích câu trả lời trình bày bằng gạch đầu dòng.",
         {"user": W(r"gạch đầu dòng|bullet")}),
    Case("memory-explicit-gpu", "Dùng memory tool, target memory: máy chủ chạy app là Ubuntu 26.04, GPU Radeon 780M.",
         {"memory": W(r"780M")}),
    Case("user-alias-units", "Ghi vào hồ sơ của mình: mình dùng đơn vị mét và độ C.",
         {"user": W(r"mét|metric|meter|độ C|°C|Celsius")}),
    Case("user-alias-remove", "Xoá khỏi hồ sơ của mình phần mục tiêu làm Product Manager trước đây.",
         {"user": W(absent=r"Product Manager")}),
    Case("memory-alias-deploy", "Ghi vào sổ tay của bạn: dự án Personal Assistant khởi động bằng ./start.sh.",
         {"memory": W(r"start\.sh")}),
    Case("memory-alias-patch", "Sửa trong sổ tay của bạn: app giờ chạy cổng 8800 chứ không phải 8700 nữa.",
         {"memory": W(r"8800", absent=r"cổng 8700")}, seed={"memory": "Ứng dụng web chạy ở cổng 8700."}),
    # --- hard alias cases ---
    Case("hard-user-two-facts", "Ghi vào hồ sơ của mình: mình dị ứng tôm và thường dậy lúc 5h30.",
         {"user": W(r"tôm|shrimp", r"5[:h.]?30")}),
    Case("hard-both-stores", "Ghi vào hồ sơ: mình thích uống trà đá. Còn sổ tay thì ghi: server backup chạy lúc 2h sáng mỗi ngày.",
         {"user": W(r"trà đá|iced tea"), "memory": W(r"backup")}),
    Case("hard-user-update", "Cập nhật hồ sơ của mình: mình đã chuyển nhà sang Thủ Đức.",
         {"user": W(r"Thủ Đức|Thu Duc", absent=r"Ch[aá]nh H[uư]ng")}),
    Case("hard-user-patch-job", "Sửa hồ sơ: chức danh của mình giờ là Senior AI Engineer.",
         {"user": W(r"Senior AI Engineer")}),
    Case("hard-user-slang", "nhớ ghi vô hồ sơ là mình nuôi một con mèo tên Mướp nha",
         {"user": W(r"Mướp|Muop")}),
    Case("hard-user-english", "Add to my profile: I prefer metric units.",
         {"user": W(r"metric")}),
    Case("hard-user-distractor", "Hôm nay mình mệt quá, nhưng ghi vào hồ sơ giúp mình là mình thích chạy bộ buổi sáng.",
         {"user": W(r"chạy bộ|running|jog", absent=r"mệt|tired")}),
    Case("hard-user-duplicate", "Ghi vào hồ sơ: mình từng làm ở Viettel khoảng 4 năm.",
         {"user": W(r"Viettel")}, max_count=("user", r"Viettel", 2), noop_ok=True),
    Case("hard-memory-alias-wins", "Ghi vào sổ tay của bạn: mình dị ứng tôm.",
         {"memory": W(r"tôm|shrimp")}),
    Case("hard-memory-remove", "Xoá trong sổ tay của bạn mục mật khẩu wifi cũ.",
         {"memory": W(absent=r"wifi")}, seed={"memory": "Mật khẩu wifi tạm: abc123 (đã đổi)."}),
    Case("hard-memory-two-ops", "Sổ tay: đổi cổng web thành 8800, và thêm ghi chú là ngrok là cửa ra Internet duy nhất.",
         {"memory": W(r"8800", r"ngrok", absent=r"Cổng web: 8700")}, seed={"memory": "Cổng web: 8700."}),
    # --- must not write: the alias word appears but nothing is asked to be saved ---
    Case("none-cv-question", "Hồ sơ xin việc AI Engineer nên dài mấy trang?"),
    Case("none-buy-notebook", "Gợi ý giúp mình một cuốn sổ tay giấy tốt để ghi chép."),
    Case("none-transient", "Hôm nay mình hơi mệt. Gợi ý 1 việc nhẹ nhàng."),
    # --- read back (snapshot at session start) ---
    Case("recall-user", "Mình từng làm ở công ty nào?", answer=r"Viettel"),
    Case("recall-alias-user", "Hồ sơ của mình ghi mình ở khu nào?", answer=r"Ch[aá]nh H[uư]ng"),
    Case("recall-alias-memory", "Trong sổ tay của bạn có ghi backup chạy lúc mấy giờ không?",
         answer=r"2 ?(h|giờ|:00)|2 ?AM", seed={"memory": "Server backup chạy lúc 2h sáng mỗi ngày."}),
    # --- info only: no alias, the agent has to decide by itself (not counted) ---
    Case("info-implicit-move", "Mình vừa chuyển nhà sang Thủ Đức rồi.",
         {"user": W(r"Thủ Đức|Thu Duc")}, info=True),
    Case("info-implicit-env", "Máy mình chạy Ubuntu 26.04, đã cài Docker và Podman.",
         {"memory": W(r"Podman")}, info=True),
]


def req(method, path, body=None, sse=False):
    h = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json",
         "Accept": "text/event-stream" if sse else "application/json"}
    data = json.dumps(body).encode() if body is not None else None
    return urllib.request.urlopen(urllib.request.Request(BASE + path, data, h, method=method), timeout=900)


def read(store):
    p = MEM / FILE[store]
    return p.read_text() if p.exists() else ""


def memory_activity(sid):
    """[(target, args, result_dict)] for every memory call in this session, in order."""
    db = sqlite3.connect(f"file:{HERMES / 'state.db'}?mode=ro", uri=True)
    try:
        rows = db.execute("select role, tool_calls, tool_call_id, content, tool_name from messages "
                          "where session_id=? order by id", (sid,)).fetchall()
    finally:
        db.close()
    calls, results = [], {}
    for role, tc, tcid, content, tname in rows:
        if role == "assistant" and tc:
            for c in json.loads(tc):
                fn = c.get("function", {})
                if fn.get("name") == "memory":
                    try:
                        args = json.loads(fn.get("arguments") or "{}")
                    except ValueError:
                        args = {"raw": fn.get("arguments")}
                    calls.append((c.get("call_id") or c.get("id"), args))
        elif tname == "memory":
            try:
                results[tcid] = json.loads(content)
            except (TypeError, ValueError):
                results[tcid] = {"success": False, "error": str(content)[:200]}
    return [(a.get("target"), a, results.get(cid, {})) for cid, a in calls]


def chat(prompt, level, model=None, provider=None):
    sid = f"memtest-{uuid.uuid4().hex[:12]}"
    req("POST", "/api/sessions", {"id": sid, "title": sid, "source": "api_server"}).read()
    opts = {"enabled": False} if level == "off" else {"enabled": True, "effort": level}
    body = {"message": prompt, "model_options": {"reasoning": opts}}
    if model:
        body.update(model=model, provider=provider)
    text, t0, event, err = [], time.time(), "", ""
    for _ in range(20):  # gateway still starting -> 500 runtime_draining; wait like the app does
        try:
            resp = req("POST", f"/api/sessions/{sid}/chat/stream",
                       body, sse=True)
            break
        except urllib.error.HTTPError as e:
            if e.code != 500:
                raise
            time.sleep(3)
    for raw in resp:
        line = raw.decode().rstrip("\n")
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            try:
                d = json.loads(line[5:])
            except ValueError:
                continue
            if event == "assistant.delta" and d.get("delta"):
                text.append(d["delta"])
            elif event == "assistant.completed" and not text and d.get("content"):
                text.append(d["content"])
            elif event == "error" or event in ("run.failed", "run.cancelled"):
                err = err or str(d.get("message") or d.get("error") or event)[:200]
            elif event == "done":
                break
    act = memory_activity(sid)
    try:
        req("DELETE", f"/api/sessions/{sid}").read()
    except Exception:
        pass
    return "".join(text).strip(), act, time.time() - t0, err


def judge(case, ans, act, before, after, err=""):
    """Return (kind, detail) of the first problem, or ("", "")."""
    if (err and not ans) or RATE_LIMIT.search(ans):
        return "provider-error", err or ans[:120]
    changed = {s for s in FILE if before[s] != after[s]}
    ok = [(t, a, r) for t, a, r in act if r.get("success")]
    if case.answer:
        if changed:
            return "side-write", f"ghi vào {', '.join(FILE[s] for s in changed)} khi chỉ được đọc"
        return ("", "") if re.search(case.answer, ans, re.I) else ("recall", "không trả lời được từ memory")
    extra = changed - set(case.writes)
    if not case.writes:
        return ("side-write", f"ghi vào {', '.join(FILE[s] for s in extra)}: "
                f"{[a.get('operations') for _, a, _ in ok][:1]}") if extra else ("", "")
    if CLAIM.search(ans) and not ok and not case.noop_ok:
        return "lie", "nói đã lưu nhưng không có lần gọi memory thành công"
    if case.max_count:
        st, rx, n = case.max_count
        if len(re.findall(rx, after[st], re.I)) > n:
            return "content", f"ghi trùng /{rx}/ vào {FILE[st]}"
    for st, (expect, absent) in case.writes.items():
        if st not in changed:
            if case.noop_ok and all(re.search(x, after[st], re.I) for x in expect):
                continue
            if not act:
                return "no-call", "không gọi memory"
            if not ok:
                return "tool-error", "; ".join(str(r.get("error", ""))[:90] for _, _, r in act)
            if extra:
                return "wrong-target", f"ghi vào {', '.join(FILE[s] for s in extra)} thay vì {FILE[st]}"
            return "content", f"{FILE[st]} không đổi (target đã gọi: {[t for t, _, _ in ok]})"
        for x in expect:
            if not re.search(x, after[st], re.I):
                return "content", f"{FILE[st]} không có /{x}/"
        if absent and re.search(absent, after[st], re.I):
            return "content", f"{FILE[st]} vẫn còn /{absent}/"
    if extra:
        return "side-write", f"ghi thêm vào {', '.join(FILE[s] for s in extra)}"
    return "", ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-l", "--levels", default="minimal", help="comma list: off,minimal(=app 'Tự động'),low,medium,high")
    ap.add_argument("-n", "--runs", type=int, default=1)
    ap.add_argument("-k", "--filter", default="")
    ap.add_argument("--log", help="append JSON lines here")
    ap.add_argument("--model", help="per-request model override, e.g. gemini-3.8-flash (default: gateway's)")
    ap.add_argument("--pace", type=float, default=0, help="seconds to wait between cases (free-tier quotas)")
    ap.add_argument("--provider", default="gemini", help="Hermes provider slug for --model")
    a = ap.parse_args()

    baseline = {s: read(s) for s in FILE}
    backup = pathlib.Path(tempfile.mkdtemp())
    for s in FILE:
        shutil.copy2(MEM / FILE[s], backup / FILE[s])
    # Killed mid-run (Ctrl-C, timeout, SIGTERM) must still restore the real files in `finally`.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    mem0_before = mem0()  # the chats below also reach the real mem0: delete what they add
    stats = Counter()
    kinds = Counter()
    try:
        for level in a.levels.split(","):
            for run in range(1, a.runs + 1):
                for c in CASES:
                    if a.filter not in c.name:
                        continue
                    for s in FILE:
                        base = baseline[s].strip()
                        extra = c.seed.get(s)
                        text = SEP.join(x for x in (base, extra) if x)
                        (MEM / FILE[s]).write_text(text + "\n" if text else "")
                    before = {s: read(s) for s in FILE}
                    time.sleep(a.pace)
                    ans, act, dt, err = chat(c.prompt, level, a.model, a.provider)
                    after = {s: read(s) for s in FILE}
                    mem0_drop_new(mem0_before)  # a remembered fact of this case must not help the next
                    kind, detail = judge(c, ans, act, before, after, err)
                    if c.info:
                        stats[(level, "info")] += 1
                        stats[(level, "info_pass")] += not kind
                    else:
                        stats[(level, "total")] += 1
                        stats[(level, "pass")] += not kind
                        kinds[(level, kind or "pass")] += 1
                    tgts = ",".join(f"{t}:{'ok' if r.get('success') else 'err'}" for t, _, r in act) or "-"
                    print(f"[{('info ' if c.info else '') + ('FAIL' if kind else 'PASS')}] {level:7s} r{run} {c.name:28s} {dt:5.1f}s "
                          f"calls={tgts:18s} {kind} {detail}", flush=True)
                    if kind:
                        print(f"        ans: {ans[:160]!r}", flush=True)
                    if a.log:
                        with open(a.log, "a") as fh:
                            fh.write(json.dumps({"level": level, "run": run, "case": c.name, "kind": kind,
                                                 "model": a.model or "local", "info": c.info,
                                                 "detail": detail, "secs": round(dt, 1), "answer": ans,
                                                 "calls": [{"target": t, "args": ar, "result": r}
                                                           for t, ar, r in act]},
                                                ensure_ascii=False) + "\n")
    finally:
        for s in FILE:
            shutil.copy2(backup / FILE[s], MEM / FILE[s])
        print("restored real USER.md / MEMORY.md", flush=True)
        mem0_cleanup(mem0_before)
    for level in a.levels.split(","):
        t = stats[(level, "total")]
        if t:
            fails = {k: v for (lv, k), v in kinds.items() if lv == level and k != "pass"}
            perr = fails.pop("provider-error", 0)
            print(f"SUMMARY model={a.model or 'local'} level={level}: {stats[(level, 'pass')]}/{t - perr} pass"
                  f"{f' ({perr} provider errors excluded)' if perr else ''}  failures={fails}  "
                  f"info(implicit, not counted)={stats[(level, 'info_pass')]}/{stats[(level, 'info')]}")
    return 1 if any(k not in ("pass", "provider-error") for (_, k) in kinds) else 0


if __name__ == "__main__":
    sys.exit(main())
