#!/usr/bin/env python3
"""Google Tasks through Hermes exactly like the app: paste an Apple Reminders export, ask for the
lists and reminders, then check what the local model actually created through the MCP server
(mcp_servers/google-tasks, compose service google-tasks).

Expected lists/tasks come from the server's own parser (scripts/parse-reminders.ts), the same
mapping the deterministic importer uses: 6 lists, dated rows go to the list in their "Danh sách"
column, indented checkboxes are subtasks. Checked per expected task:
  found     a task with (almost) the same title in the right list
  anywhere  ... in any list (the model may split a list by its ### groups)
  due       dated rows: dueDate = that day
  time      rows with a time: the time is in notes (Google Tasks has no time field)
  repeat    recurring rows: the recurrence is in notes
  nested    indented checkboxes (Todo): created as a subtask of the right parent
plus lists created, extra and duplicate tasks, tool calls, time.

    bench/app_google_tasks_suite.py --mock     # PA_GTASKS_MOCK=1 stack: empties the fake Google first
    bench/app_google_tasks_suite.py --real     # YOUR Google account: creates real lists/tasks, deletes nothing

Default file: mcp_servers/google-tasks/data/reminders.md (gitignored, personal). One chat turn can
take many minutes: run it in the background; a progress bar counts the tasks created so far.
The chat and the mem0 memories it produced are deleted afterwards (--keep to keep them).
Exit 1 if fewer than --min-found of the expected tasks were found.
"""
import argparse
import difflib
import json
import pathlib
import re
import subprocess
import sys
import threading
import time
import unicodedata

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from app_session_search_suite import chat, delete_session  # noqa: E402
from app_web_research_suite import turn_calls  # noqa: E402
from mem0_cleanup import mem0, mem0_cleanup  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
DC = str(ROOT / "dc")
IMAGE_SVC = "google-tasks"

PROMPT = ("Đây là danh sách nhắc nhở mình xuất từ Apple Reminders. Tạo giúp mình các list và nhắc nhở "
          "tương ứng trong Google Tasks: mỗi danh sách là một list, giữ ngày hạn, giờ và kiểu lặp lại, "
          "việc con thì để thành việc con.\n\n{md}")
GO_ON = "Đúng rồi, tạo hết luôn nhé, không cần hỏi lại."


def sh(*args, stdin=None):
    return subprocess.run(args, input=stdin, capture_output=True, text=True, check=True).stdout


def dump(count=False):
    out = sh(DC, "exec", "-T", IMAGE_SVC, "node", "scripts/dump.ts", *(["--count"] if count else []))
    return json.loads(out)


def expected(md_path):
    """The server's parser, run in its image (no Node needed on the host)."""
    out = sh("docker", "run", "--rm", "-i", "--entrypoint", "sh", image(), "-c",
             "cat > /tmp/r.md && node scripts/parse-reminders.ts /tmp/r.md 2>/dev/null",
             stdin=md_path.read_text())
    return json.loads(out)


def image():
    cid = sh(DC, "ps", "-q", IMAGE_SVC).strip()
    if not cid:
        sys.exit("google-tasks chưa chạy: bật stack bằng ./start.sh (hoặc PA_GTASKS_MOCK=1 ./start.sh)")
    return sh("docker", "inspect", "-f", "{{.Config.Image}}", cid).strip()


def norm(s):
    s = unicodedata.normalize("NFC", s or "").casefold().replace("hoá", "hóa")
    s = re.sub(r"[*_`]|\s[–—-]\s", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def similar(a, b):
    a, b = norm(a), norm(b)
    return a == b or (len(a) > 3 and (a in b or b in a)) or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def flatten(tasks, parent=None):
    for t in tasks:
        yield t, parent
        yield from flatten(t.get("children") or [], t)


def progress(stop, total, t0):
    while not stop.wait(15):
        try:
            n = dump(count=True)["tasks"]
        except Exception:  # noqa: BLE001 - the server may be busy; next tick
            continue
        pct = min(100, round(100 * n / total))
        bar = "#" * (pct // 10) + "-" * (10 - pct // 10)
        print(f"\r  [{bar}] {pct:3d}% {n}/{total} task · {int(time.time() - t0)} s ", end="", flush=True)


def grade(want, have):
    by_list = {norm(l["title"]): l for l in have}
    rows, used = [], set()
    for wl in want:
        hl = by_list.get(norm(wl["title"]))
        ids = {t["id"]: t for t in (hl or {}).get("tasks", [])}
        for t, parent in flatten(wl["tasks"]):
            # Best match, not the first: "Pay November bill" and "Pay December bill" are 0.9 alike.
            cand = [h for h in ids.values() if h["id"] not in used and similar(t["title"], h["title"])]
            hit = max(cand, key=lambda h: difflib.SequenceMatcher(None, norm(t["title"]), norm(h["title"])).ratio(),
                      default=None)
            r = {"list": wl["title"], "title": t["title"], "found": bool(hit)}
            notes = norm(hit.get("notes")) if hit else ""
            if t.get("dueDate"):
                r["due"] = bool(hit) and hit.get("due") == t["dueDate"]
            want_notes = t.get("notes") or ""
            if m := re.search(r"Giờ: (\d{1,2}:\d{2})", want_notes):
                r["time"] = bool(hit) and m[1].lstrip("0") in notes
            if m := re.search(r"Lặp lại: ([^·]+)", want_notes):
                r["repeat"] = bool(hit) and norm(m[1]) in notes
            if parent and wl["title"] == "Todo":  # real nesting in the export (indented checkboxes)
                p = ids.get(hit.get("parentId")) if hit else None
                r["nested"] = bool(p) and similar(parent["title"], p["title"])
            if hit:
                used.add(hit["id"])
            rows.append(r)
    extra = [(l["title"], t["title"]) for l in have for t in l["tasks"] if t["id"] not in used]
    lists_ok = sum(norm(w["title"]) in by_list for w in want)
    # Lenient: the title exists in SOME list (the model may split a list into its ### groups).
    titles = [t["title"] for l in have for t in l["tasks"]]
    for r in rows:
        r["anywhere"] = r["found"] or any(similar(r["title"], h) for h in titles)
    seen, dups = set(), 0
    for l in have:
        for t in l["tasks"]:
            k = (norm(l["title"]), norm(t["title"]), t.get("parentId"))
            dups += k in seen
            seen.add(k)
    return rows, extra, lists_ok, dups


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true", help="fake Google (PA_GTASKS_MOCK=1 stack); emptied first")
    mode.add_argument("--real", action="store_true", help="your Google account; nothing is deleted")
    ap.add_argument("--file", type=pathlib.Path, default=ROOT / "mcp_servers/google-tasks/data/reminders.md")
    ap.add_argument("--level", default="minimal", help="reasoning effort like the app (off/minimal/low/...)")
    ap.add_argument("--min-found", type=float, default=0.9)
    ap.add_argument("--keep", action="store_true", help="keep the chat and its mem0 memories")
    ap.add_argument("--log", type=pathlib.Path, help="append the result as one JSON line")
    a = ap.parse_args()

    if a.mock:
        logs = sh(DC, "logs", "--tail", "50", IMAGE_SVC)
        if "MOCK Google Tasks API" not in logs:
            sys.exit("google-tasks không ở chế độ mock: bật stack bằng PA_GTASKS_MOCK=1 ./start.sh")
        sh(DC, "restart", IMAGE_SVC)  # the fake Google lives in RAM: restart = empty
        for _ in range(40):
            try:
                dump(count=True)
                break
            except subprocess.CalledProcessError:
                time.sleep(0.5)
    want = expected(a.file)
    total = sum(1 for wl in want for _ in flatten(wl["tasks"]))
    before = dump()
    print(f"Mong đợi: {len(want)} list, {total} task · đang có: {len(before)} list, "
          f"{sum(len(l['tasks']) for l in before)} task ({'mock' if a.mock else 'tài khoản thật'})")

    mem_before = None if a.keep else mem0()
    sid, t0, turns, err = None, time.time(), [], ""
    stop = threading.Event()
    threading.Thread(target=progress, args=(stop, total, t0), daemon=True).start()
    try:
        sid, ans, secs, err = chat(PROMPT.format(md=a.file.read_text()), a.level)
        turns.append({"answer": ans, "secs": round(secs), "err": err})
        if not err and dump(count=True)["tasks"] <= sum(len(l["tasks"]) for l in before):
            # Asked for confirmation instead of doing it: answer like the user would, once.
            _, ans, secs, err = chat(GO_ON, a.level, sid=sid)
            turns.append({"answer": ans, "secs": round(secs), "err": err})
        stop.set()
        print()
        have = dump()
        calls = [c for turn in turn_calls(sid) for c in turn]
    finally:
        stop.set()
        if sid and not a.keep:
            delete_session(sid)
        if mem_before is not None:
            mem0_cleanup(mem_before)

    rows, extra, lists_ok, dups = grade(want, have)
    n = len(rows)
    score = {k: (sum(r[k] for r in rows if k in r), sum(k in r for r in rows))
             for k in ("found", "anywhere", "due", "time", "repeat", "nested")}
    tools = {}
    for name, _ in calls:
        tools[name] = tools.get(name, 0) + 1
    print(f"\nLượt chat: {len(turns)} · {sum(t['secs'] for t in turns)} s · lỗi: {err or 'không'}")
    print(f"Tool: {json.dumps(tools, ensure_ascii=False)}")
    print(f"List: {lists_ok}/{len(want)} mong đợi · {len(have)} list sau khi chạy (trước: {len(before)})")
    for k, (got, of) in score.items():
        print(f"{k:8s} {got}/{of}")
    print(f"Task thừa: {len(extra)} · trùng: {dups}")
    for r in rows:
        bad = [k for k in ("found", "due", "time", "repeat", "nested") if r.get(k) is False]
        if bad:
            print(f"  ✗ {r['list']} / {r['title']}: {', '.join(bad)}")
    for l, t in extra[:20]:
        print(f"  + {l} / {t}")
    print("\nTrả lời cuối:\n" + (turns[-1]["answer"] if turns else ""))
    if a.log:
        with a.log.open("a") as f:
            f.write(json.dumps({"when": time.strftime("%F %T"), "mode": "mock" if a.mock else "real",
                                "level": a.level, "turns": turns, "tools": tools, "lists": [lists_ok, len(want)],
                                "score": score, "dups": dups, "extra": extra, "rows": rows}, ensure_ascii=False) + "\n")
    return 0 if score["found"][0] >= a.min_found * n else 1


if __name__ == "__main__":
    sys.exit(main())
