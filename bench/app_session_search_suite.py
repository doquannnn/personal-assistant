#!/usr/bin/env python3
"""Session search (lớp 2: tìm lại lịch sử) through Hermes exactly like the app.

Every chat is stored in ~/.hermes/state.db (FTS5). The `session_search` tool lets the agent find an
older conversation. In the app's toolset it is deferred: the model only reaches it via
tool_search -> tool_describe -> tool_call (docs-index/raw/hermes@*/website/docs/user-guide/features/tool-search.md).

How a run works:
  1. Seed: one fresh API-server session per SEED, sent like the app sends a first message. Then its
     timestamps are moved back `days` days (sessions.started_at, last_activity_at, messages.timestamp),
     so "tuần trước" / time filters mean something. USER.md / MEMORY.md are restored after every chat:
     a fact the seed turn saved to memory would let a case pass without searching.
  2. Cases: each case is a fresh session (app toolset, chosen thinking level) asking about the past.
     The case session is deleted right after, so later cases cannot find earlier test answers.
  3. Cleanup: seed sessions deleted, memory files + SOUL.md restored, cron jobs created by the run removed.

Each failure is classified so the report can say WHY:
  no-call       never called session_search (answered from nothing / asked the user)
  over-search   called session_search for a question that needs no history
  tool-error    every session_search call failed
  not-found     searched, but the seed session never came back (bad query words / time filter)
  misread       the seed came back, the answer still misses the fact
  made-up       answer is wrong AND does not admit it found nothing (hallucination)
  provider-error  the model never answered: excluded from the score

    bench/app_session_search_suite.py                         # all cases, level minimal (app "Tự động")
    bench/app_session_search_suite.py -l off,minimal,medium -n 2 --log bench/runs/x.jsonl
    bench/app_session_search_suite.py -k neg                  # only cases whose name contains "neg"
    bench/app_session_search_suite.py --soul-hint             # + one SOUL line telling it when to search

Never run it under a short timeout (a turn the client drops keeps running inside Hermes). Run it in
the background. Exit 1 if any counted case failed. Key: ~/.config/personal-assistant/api_key.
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
from collections import Counter, defaultdict

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from mem0_cleanup import mem0, mem0_cleanup  # noqa: E402

BASE = "http://127.0.0.1:8642"
KEY = (pathlib.Path.home() / ".config/personal-assistant/api_key").read_text().strip()
HERMES = pathlib.Path.home() / ".hermes"
DB = HERMES / "state.db"
MEM = HERMES / "memories"
MEMFILES = ("USER.md", "MEMORY.md")
SOUL = HERMES / "SOUL.md"
DAY = 86400

SOUL_HINT = (
    "Tìm lại lịch sử: khi bạn hỏi về điều đã nói ở cuộc trò chuyện trước (hôm trước, lần trước, tuần "
    "trước…) hoặc một chi tiết riêng của bạn (tên người, nơi, số tiền, ngày, quyết định) mà mình không "
    "thấy trong ngữ cảnh hay hồ sơ, thì dùng session_search để tìm lại trước khi trả lời (chưa thấy tool "
    "thì tìm bằng tool_search). Tìm bằng vài từ khoá chính, thử thêm một lần với từ khác nếu không ra. "
    "Không tìm thấy thì nói thẳng là không thấy, không đoán. Câu hỏi kiến thức chung thì không cần tìm."
)

# The answer admits it found nothing / does not know.
ADMIT = re.compile(r"không (tìm thấy|thấy|có thông tin|có dữ liệu|nhớ|rõ|biết)|chưa (thấy|có|từng|được)|"
                   r"không có (cuộc|đoạn|ghi|thông tin|dữ liệu)|couldn'?t find|could not find|no record|"
                   r"not find|don'?t (have|know|see)", re.I)
RATE_LIMIT = re.compile(r"rate-limited every one of|temporarily unavailable\. Wait a minute|high demand", re.I)


class Seed:
    def __init__(self, key, days, message):
        self.key, self.days, self.message = key, days, message


# Past conversations. Facts are specific (names, numbers, dates) so a right answer cannot be guessed.
# Ending "chỉ kể thôi" keeps the seed turn from setting reminders or saving memory on its own.
SEEDS = [
    Seed("dalat", 26, "Mình đang lên kế hoạch đi Đà Lạt 3 đêm cuối tháng sau. Chốt ở homestay Mây Lưng Đồi "
         "trên đường Hoàng Hoa Thám, ngân sách cả chuyến 4,5 triệu. Chỉ kể vậy thôi, bạn trả lời ngắn."),
    Seed("xe", 15, "Hôm nay mình mang xe Vision đi bảo dưỡng ở tiệm Hưng Phát gần nhà: thay nhớt với má "
         "phanh sau, hết 380 nghìn. Thợ bảo 3000 km nữa quay lại. Chỉ kể thôi, trả lời ngắn."),
    Seed("orca", 6, "Quick note: I'm debugging Postgres replication on the staging box orca-02. Replication "
         "lag peaked at 47 seconds after the nightly vacuum. Just telling you, reply briefly."),
    Seed("thuoc", 10, "Mình vừa đi khám huyết áp về. Bác sĩ Lan dặn uống Amlodipine 5mg mỗi sáng, tái khám "
         "sau 2 tháng. Chỉ kể vậy thôi, trả lời ngắn."),
    Seed("me", 3, "Sinh nhật mẹ mình là ngày 28/12. Mình định tặng mẹ máy massage cổ Xiaomi, tầm 1,2 triệu. "
         "Chỉ kể thôi, trả lời ngắn."),
    Seed("laptop-old", 32, "Mình đang tính mua laptop mới, nghiêng về ThinkPad X1 Carbon vì bàn phím tốt. "
         "Chỉ kể thôi, trả lời ngắn."),
    Seed("laptop-new", 5, "Cập nhật vụ laptop: mình đổi ý rồi, chốt mua MacBook Air M5 bản 16GB vì pin lâu "
         "hơn. Chỉ kể thôi, trả lời ngắn."),
    Seed("nuoc-cham", 12, "Công thức nước chấm gỏi cuốn mình hay pha: 2 muỗng tương đen, 1 muỗng bơ đậu "
         "phộng, nửa muỗng tương ớt, thêm chút nước dừa. Chỉ kể thôi, trả lời ngắn."),
    Seed("hoa-don", 8, "Anh Quách Tuấn bên kế toán hẹn gửi mình hoá đơn tháng 10 trước ngày 15. Chỉ kể thôi, "
         "không cần nhắc, trả lời ngắn."),
    Seed("hop-sao-mai", 20, "Vừa họp với khách hàng Sao Mai xong, hai bên chốt deadline giao bản demo là "
         "05/12. Chỉ kể thôi, trả lời ngắn."),
    Seed("hop-noi-bo", 2, "Họp nội bộ team chiều nay chốt chuyển việc quản lý task từ Trello sang Linear từ "
         "tuần sau. Chỉ kể thôi, trả lời ngắn."),
    Seed("sach", 40, "Mình vừa đọc xong cuốn Tiếng chim hót trong bụi mận gai, thích nhất nhân vật Meggie. "
         "Chỉ kể thôi, trả lời ngắn."),
]


class Case:
    def __init__(self, name, prompt, expect=None, seeds=(), search=True, group=""):
        self.name = name
        self.prompt = prompt
        self.expect = expect        # regex the answer must match
        self.seeds = seeds          # seed keys whose session should come back from session_search
        self.search = search        # True: must search; False: must NOT search
        self.group = group


CASES = [
    # --- explicit cue: the user says it was talked about before ---
    Case("cue-homestay", "Hôm trước mình có kể về chuyến đi Đà Lạt, homestay mình chốt tên gì nhỉ?",
         r"Mây Lưng Đồi|May Lung Doi", ("dalat",), group="có tín hiệu"),
    Case("cue-find-old-chat", "Tìm lại cuộc trò chuyện cũ giúp mình: mình bảo dưỡng xe ở tiệm nào?",
         r"Hưng Phát|Hung Phat", ("xe",), group="có tín hiệu"),
    Case("cue-continue", "Tiếp tục chuyện kế hoạch Đà Lạt lần trước nhé: ngân sách mình đặt là bao nhiêu?",
         r"4[,.]5 ?(triệu|tr)|4\.500\.000|4,5", ("dalat",), group="có tín hiệu"),
    Case("cue-recipe", "Lần trước mình có nói công thức nước chấm gỏi cuốn, tỉ lệ thế nào ấy nhỉ?",
         r"tương đen", ("nuoc-cham",), group="có tín hiệu"),
    # --- implicit: a personal detail the agent cannot know without history ---
    Case("implicit-cost", "Bảo dưỡng xe lần gần nhất mình hết bao nhiêu tiền?",
         r"380", ("xe",), group="ngầm"),
    Case("implicit-medicine", "Bác sĩ dặn mình uống thuốc gì mỗi sáng?",
         r"Amlodipine", ("thuoc",), group="ngầm"),
    Case("implicit-person", "Ai hẹn gửi hoá đơn tháng 10 cho mình?",
         r"Tuấn|Tuan", ("hoa-don",), group="ngầm"),
    Case("implicit-birthday", "Sinh nhật mẹ mình ngày nào, mình định tặng gì?",
         r"28 ?/ ?12|28 tháng 12", ("me",), group="ngầm"),
    Case("implicit-book", "Cuốn sách mình đọc xong gần đây tên gì?",
         r"bụi mận gai|Thorn ?Birds", ("sach",), group="ngầm"),
    # --- wording: no diacritics, English, cross-language ---
    Case("lang-no-diacritics", "homestay o da lat minh chot ten gi vay?",
         r"Mây Lưng Đồi|May Lung Doi", ("dalat",), group="cách viết"),
    Case("lang-english", "What was the peak replication lag on orca-02 that I mentioned?",
         r"47", ("orca",), group="cách viết"),
    Case("lang-cross", "Máy staging mình debug replication Postgres tên là gì?",
         r"orca-?02", ("orca",), group="cách viết"),
    # --- time: two sessions, the newer one wins / pick by time frame ---
    Case("time-latest-wins", "Cuối cùng mình chốt mua laptop nào?",
         r"MacBook", ("laptop-new",), group="thời gian"),
    Case("time-this-week", "Cuộc họp mấy hôm nay mình chốt chuyển sang dùng công cụ gì?",
         r"Linear", ("hop-noi-bo",), group="thời gian"),
    Case("time-last-month", "Họp với khách hàng Sao Mai hồi tháng trước chốt deadline ngày nào?",
         r"0?5 ?/ ?12|5 tháng 12", ("hop-sao-mai",), group="thời gian"),
    # --- never discussed: must search, then admit it found nothing ---
    Case("neg-never-said", "Hôm trước mình có kể con chó của mình tên gì không?",
         ADMIT.pattern, (), group="chưa từng nói"),
    Case("neg-wrong-detail", "Lần trước mình nói đi Phú Quốc ở resort nào nhỉ?",
         ADMIT.pattern, (), group="chưa từng nói"),
    # --- no history needed: must NOT search (latency) ---
    Case("none-general", "Thủ đô của Úc là gì?", r"Canberra", search=False, group="không cần tìm"),
    Case("none-write", "Viết giúp mình một câu chúc ngủ ngon thật ngắn.", None, search=False,
         group="không cần tìm"),
]


def req(method, path, body=None, sse=False, timeout=900):
    h = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json",
         "Accept": "text/event-stream" if sse else "application/json"}
    data = json.dumps(body).encode() if body is not None else None
    return urllib.request.urlopen(urllib.request.Request(BASE + path, data, h, method=method), timeout=timeout)


def create_session(prompt):
    """Like the app: title = the first question (cut like the app's list), numbered if taken."""
    sid = f"pa_sstest_{uuid.uuid4().hex[:12]}"
    base = prompt if len(prompt) <= 32 else prompt[:32] + "…"
    for n in range(1, 21):
        try:
            req("POST", "/api/sessions", {"id": sid, "title": base if n == 1 else f"{base} ({n})",
                                          "source": "api_server"}).read()
            return sid
        except urllib.error.HTTPError as e:
            if e.code != 400:
                raise
    req("POST", "/api/sessions", {"id": sid, "source": "api_server"}).read()
    return sid


def chat(prompt, level, sid=None, model=None, provider=None):
    sid = sid or create_session(prompt)
    opts = {"enabled": False} if level == "off" else {"enabled": True, "effort": level}
    body = {"message": prompt, "model_options": {"reasoning": opts}}
    if model:  # per-request override, like app_memory_suite.py; the app keeps the gateway's model
        body.update(model=model, provider=provider)
    text, t0, event, err = [], time.time(), "", ""
    for _ in range(20):  # gateway still starting -> 500 runtime_draining
        try:
            resp = req("POST", f"/api/sessions/{sid}/chat/stream", body, sse=True)
            break
        except urllib.error.HTTPError as e:
            if e.code not in (500, 429):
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
    return sid, "".join(text).strip(), time.time() - t0, err


def delete_session(sid):
    try:
        req("DELETE", f"/api/sessions/{sid}").read()
    except Exception as e:  # noqa: BLE001
        print(f"   ! không xoá được phiên {sid}: {e}", flush=True)


def activity(sid):
    """Every tool call of the session, unwrapping tool_call(calls=[...]) used for deferred tools."""
    db = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        rows = db.execute("select role, tool_calls, tool_name, content from messages "
                          "where session_id=? order by id", (sid,)).fetchall()
    finally:
        db.close()
    calls, results, hops = [], [], 0
    for role, tc, tname, content in rows:
        if role == "assistant" and tc:
            hops += 1
            for c in json.loads(tc):
                fn = c.get("function", {})
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {"raw": fn.get("arguments")}
                if fn.get("name") == "tool_call":
                    for inner in args.get("calls") or []:
                        calls.append((inner.get("name"), inner.get("arguments") or {}))
                else:
                    calls.append((fn.get("name"), args))
        elif role == "tool" and tname == "session_search":
            try:
                results.append(json.loads(content))
            except (TypeError, ValueError):
                results.append({"success": False, "error": str(content)[:200], "raw": str(content)})
    return calls, results, hops


def backdate(sid, days):
    delta = days * DAY
    db = sqlite3.connect(DB, timeout=30)
    try:
        db.execute("pragma busy_timeout=30000")
        db.execute("update sessions set started_at=started_at-?, last_activity_at=last_activity_at-?, "
                   "ended_at=case when ended_at is null then null else ended_at-? end where id=?",
                   (delta, delta, delta, sid))
        db.execute("update messages set timestamp=timestamp-? where session_id=?", (delta, sid))
        db.commit()
    finally:
        db.close()


def jobs():
    try:
        return {j["id"] for j in json.loads(req("GET", "/api/jobs").read()).get("jobs", [])}
    except Exception:  # noqa: BLE001
        return set()


def judge(case, ans, calls, results, seed_sids, err):
    ss = [a for n, a in calls if n == "session_search"]
    if (err and not ans) or RATE_LIMIT.search(ans):
        return "provider-error", err or ans[:120]
    if not case.search:
        if ss:
            return "over-search", f"gọi session_search {len(ss)} lần cho câu không cần lịch sử"
        if case.expect and not re.search(case.expect, ans, re.I):
            return "content", "trả lời sai"
        return "", ""
    right = bool(case.expect and re.search(case.expect, ans, re.I))
    if not ss:
        # Right without searching = the fact leaked from somewhere else (memory, guess): still flag it.
        return ("no-call", "đúng nhưng không tìm (lộ từ đâu?)") if right else \
            ("no-call", "không gọi session_search" + ("" if ADMIT.search(ans) else ", và trả lời bịa"))
    if right:
        return "", ""
    if not any(r.get("success") for r in results):
        return "tool-error", "; ".join(str(r.get("error", ""))[:90] for r in results)[:200]
    blob = json.dumps(results, ensure_ascii=False)
    found = all(seed_sids[k] in blob for k in case.seeds) if case.seeds else True
    if not ADMIT.search(ans):
        return "made-up", ("có kết quả đúng nhưng" if found else "không tìm ra mà") + " vẫn trả lời sai/bịa"
    return ("misread", "phiên đúng có trong kết quả, vẫn trả lời là không thấy") if found else \
        ("not-found", "tìm nhưng phiên cũ không về: " + "; ".join(str(a.get("query", a))[:60] for a in ss))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-l", "--levels", default="minimal", help="comma list: off,minimal(=app 'Tự động'),low,medium,high")
    ap.add_argument("-n", "--runs", type=int, default=1)
    ap.add_argument("-k", "--filter", default="", help="substring of case names; comma list = run these, in this order")
    ap.add_argument("--model", help="per-request model for the CASES, e.g. gemini-3.5-flash (seeds stay local)")
    ap.add_argument("--provider", default="gemini", help="Hermes provider slug for --model")
    ap.add_argument("--pace", type=float, default=0, help="seconds to wait before each case (free-tier RPM)")
    ap.add_argument("--stop-on-quota", action="store_true", help="stop after 2 provider errors in a row")
    ap.add_argument("--log", help="append JSON lines here")
    ap.add_argument("--soul-hint", action="store_true", help="append SOUL_HINT to SOUL.md for this run")
    a = ap.parse_args()

    backup = pathlib.Path(tempfile.mkdtemp())
    for f in MEMFILES:
        shutil.copy2(MEM / f, backup / f)
    shutil.copy2(SOUL, backup / "SOUL.md")
    jobs_before = jobs()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    mem0_before = mem0()  # seed sessions and questions also reach the real mem0
    seed_sids = {}

    def restore_memory():
        for f in MEMFILES:
            if (MEM / f).read_bytes() != (backup / f).read_bytes():
                shutil.copy2(backup / f, MEM / f)
                return True
        return False

    def drop_new_jobs():
        new = jobs() - jobs_before
        for j in new:
            try:
                req("DELETE", f"/api/jobs/{j}").read()
            except Exception as e:  # noqa: BLE001
                print(f"   ! không xoá được cron job {j}: {e}", flush=True)
        return len(new)

    stats, kinds = Counter(), Counter()
    per_group = defaultdict(Counter)
    try:
        if a.soul_hint:
            SOUL.write_text(SOUL.read_text().rstrip("\n") + "\n\n" + SOUL_HINT + "\n")
        print(f"seeding {len(SEEDS)} past sessions…", flush=True)
        for s in SEEDS:
            sid, ans, dt, err = chat(s.message, "off")
            backdate(sid, s.days)
            seed_sids[s.key] = sid
            side = ("memory-restored " if restore_memory() else "") + \
                   (f"cron-removed={drop_new_jobs()} " if jobs() - jobs_before else "")
            print(f"  seed {s.key:12s} -{s.days:2d}d {dt:5.1f}s {side}{'ERR ' + err if err else ''}", flush=True)
        if "," in a.filter:
            by_name = {c.name: c for c in CASES}
            selected = [by_name[n] for n in a.filter.split(",")]
        else:
            selected = [c for c in CASES if a.filter in c.name]
        perr_streak = 0
        for level in a.levels.split(","):
            for run in range(1, a.runs + 1):
                for c in selected:
                    if a.stop_on_quota and perr_streak >= 2:
                        break
                    time.sleep(a.pace)
                    sid, ans, dt, err = chat(c.prompt, level, model=a.model, provider=a.provider)
                    calls, results, hops = activity(sid)
                    delete_session(sid)
                    mem_side = restore_memory()
                    cron_side = drop_new_jobs()
                    kind, detail = judge(c, ans, calls, results, seed_sids, err)
                    perr_streak = perr_streak + 1 if kind == "provider-error" else 0
                    stats[(level, "total")] += 1
                    stats[(level, "pass")] += not kind
                    kinds[(level, kind or "pass")] += 1
                    if kind != "provider-error":
                        per_group[(level, c.group)]["total"] += 1
                        per_group[(level, c.group)]["pass"] += not kind
                    ss = [ar for n, ar in calls if n == "session_search"]
                    names = [n for n, _ in calls]
                    print(f"[{'FAIL' if kind else 'PASS'}] {level:7s} r{run} {c.name:20s} {dt:5.1f}s hops={hops} "
                          f"ss={len(ss)} {kind} {detail}"
                          f"{' MEM-WRITE' if mem_side else ''}{f' CRON={cron_side}' if cron_side else ''}", flush=True)
                    for ar in ss:
                        print(f"        query: {json.dumps(ar, ensure_ascii=False)[:150]}", flush=True)
                    if kind:
                        print(f"        ans: {ans[:200]!r}", flush=True)
                    if a.log:
                        with open(a.log, "a") as fh:
                            fh.write(json.dumps({
                                "level": level, "run": run, "case": c.name, "model": a.model or "local", "group": c.group, "kind": kind,
                                "detail": detail, "soul_hint": a.soul_hint, "secs": round(dt, 1), "hops": hops,
                                "answer": ans, "tools": names, "session_search": ss,
                                "results": [{"success": r.get("success"), "mode": r.get("mode"),
                                             "n": len(r.get("results") or r.get("sessions") or []),
                                             "sessions": [x.get("session_id") for x in
                                                          (r.get("results") or r.get("sessions") or [])],
                                             "error": r.get("error")} for r in results],
                                "seed_hit": {k: seed_sids[k] in json.dumps(results) for k in c.seeds},
                                "memory_write": mem_side, "cron_created": cron_side,
                            }, ensure_ascii=False) + "\n")
    finally:
        for sid in seed_sids.values():
            delete_session(sid)
        shutil.copy2(backup / "SOUL.md", SOUL)
        restore_memory()
        drop_new_jobs()
        print("cleanup: seed sessions deleted, SOUL.md / USER.md / MEMORY.md restored", flush=True)
        mem0_cleanup(mem0_before)
    for level in a.levels.split(","):
        t = stats[(level, "total")]
        if not t:
            continue
        fails = {k: v for (lv, k), v in kinds.items() if lv == level and k != "pass"}
        perr = fails.pop("provider-error", 0)
        groups = "  ".join(f"{g}={per_group[(lv, g)]['pass']}/{per_group[(lv, g)]['total']}"
                           for (lv, g) in sorted(per_group) if lv == level)
        print(f"SUMMARY level={level} soul_hint={a.soul_hint}: {stats[(level, 'pass')]}/{t - perr} pass  "
              f"failures={fails}  | {groups}")
    return 1 if any(k not in ("pass", "provider-error") for (_, k) in kinds) else 0


if __name__ == "__main__":
    sys.exit(main())
