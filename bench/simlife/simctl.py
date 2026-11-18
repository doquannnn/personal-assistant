#!/usr/bin/env python3
"""The only command the simulation's Claude agents may run.

    simctl new <label>                               start a conversation, prints its id
    simctl say <session> "<text>" [--expect JSON]    send one message to the assistant
    simctl truth                                     what is really in Google ([SIM] items only)
    simctl contact                                   the e-mail address of the made-up contact
    simctl mail "<subject>" "<body>"                 drop a mail into the inbox, as if someone wrote in
    simctl turns                                     this night's conversation so far
    simctl bugs                                      known bugs (reuse their key when you see one again)
    simctl coverage                                  how often each tool has been exercised
    simctl bug --area A --key K --severity S --title T --steps X --evidence "verbatim quote" --session ID --turn N
"""
import argparse
import fcntl
import json
import os
import re
import sys
import time

import bugs
import oracle
import simlib

TOOLS = ["find_tasklists", "add_tasklists", "update_tasklists", "find_tasks", "find_tasks_by_date", "add_tasks", "update_tasks",
         "complete_tasks", "uncomplete_tasks", "move_task", "delete_object", "get_overview", "calendar_list_events",
         "calendar_create_event", "calendar_update_event", "calendar_delete_event", "gmail_search", "gmail_read", "gmail_send",
         "gmail_draft"]


def day():
    return os.environ.get("SIM_DAY") or simlib.sim_day()


def turns_file(d=None):
    return simlib.night_dir(d or day()) / "turns.jsonl"


def do_say(session, text, expect=None, phase=None, wait=True):
    """Run and judge one turn. Returns the dict shown to the agent; {"stop": reason} when the night's budget is spent."""
    phase = phase or os.environ.get("SIM_PHASE", "manual")
    max_turns = int(os.environ.get("SIM_MAX_TURNS", 40))
    deadline = float(os.environ.get("SIM_DEADLINE", "inf"))
    with open(simlib.DATA / "say.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        done = simlib.read_jsonl(turns_file())
        if len(done) >= max_turns:
            return {"stop": f"đã đủ {max_turns} lượt của đêm nay, hãy kết thúc"}
        if time.time() >= deadline:
            return {"stop": "hết giờ của giai đoạn này, hãy kết thúc"}
        if wait and not simlib.wait_for_quiet():
            return {"stop": "người dùng thật đang chat, hãy kết thúc giai đoạn này"}
        t0 = time.time()
        result = simlib.chat(session, text)
        t1 = time.time()
        time.sleep(1.5)  # the MCP container finishes writing guard.jsonl
        rows = [r for r in simlib.guard_rows(t0, t1 + 1) if r.get("actor") == "assistant"]
        prev = next((t["reply"] for t in reversed(done) if t.get("session") == session), "")
        turn = {"n": len(done) + 1, "ts": round(t0), "phase": phase, "session": session, "user": text, "expect": expect or [], **result}
        found = []
        for f in oracle.check_turn(turn, rows, prev):
            bug, state = bugs.add(f, day())
            found.append({"id": bug["id"], "state": state, "title": bug["title"]})
        turn["findings"] = found
        turn["writes"] = [{k: r.get(k) for k in ("kind", "title", "start", "due") if r.get(k)} for r in rows
                          if r.get("decision") == "allow" and oracle.WRITE.match(r.get("kind", ""))]
        with open(turns_file(), "a", encoding="utf-8") as f:
            f.write(json.dumps(turn, ensure_ascii=False) + "\n")
        return {"turn": turn["n"], "reply": turn["reply"], "error": turn["error"], "seconds": turn["dur"],
                "tools": [{"name": c["name"], "ok": c.get("ok")} for c in turn["tools"]], "writes": turn["writes"], "oracle": found}


def record_bug(a):
    hay = re.sub(r"\s+", " ", turns_file().read_text(encoding="utf-8") if turns_file().exists() else "")
    hay = hay.replace('\\"', '"').replace("\\n", " ")
    needle = re.sub(r"\s+", " ", a.evidence).strip()
    if len(needle) < 12 or needle not in re.sub(r"\s+", " ", hay):
        return {"rejected": "evidence phải là đoạn trích nguyên văn (ít nhất 12 ký tự) từ `simctl turns`"}
    bug, state = bugs.add({"area": a.area, "key": a.key, "severity": a.severity, "title": a.title, "steps": a.steps, "source": "triage",
                           "evidence": a.evidence, "session": a.session, "turn": a.turn}, day())
    return {"id": bug["id"], "state": state}


def coverage():
    counts = dict.fromkeys(TOOLS, 0)
    for f in simlib.NIGHTS.glob("*/turns.jsonl"):
        for t in simlib.read_jsonl(f):
            for c in t.get("tools", []):
                if c.get("name") in counts:
                    counts[c["name"]] += 1
    return dict(sorted(counts.items(), key=lambda kv: kv[1]))


def contact_address():
    me = simlib.guarded_google("sim").me()
    local, _, domain = me.partition("@")
    return f"{local}+sim@{domain}"


def main(argv=None):
    p = argparse.ArgumentParser(prog="simctl", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("new").add_argument("label")
    s = sub.add_parser("say")
    s.add_argument("session"), s.add_argument("text"), s.add_argument("--expect", default="[]")
    for name in ("truth", "contact", "turns", "bugs", "coverage"):
        sub.add_parser(name)
    m = sub.add_parser("mail")
    m.add_argument("subject"), m.add_argument("body")
    b = sub.add_parser("bug")
    for name in ("area", "key", "title", "steps", "evidence"):
        b.add_argument(f"--{name}", required=True)
    b.add_argument("--severity", required=True, choices=bugs.SEVERITY)
    b.add_argument("--session", default=""), b.add_argument("--turn", type=int, default=0)
    a = p.parse_args(argv)
    if a.cmd == "new":
        out = {"session": simlib.new_session(re.sub(r"[^a-z0-9]+", "-", a.label.lower())[:24] or "chat")}
    elif a.cmd == "say":
        expect = json.loads(a.expect)
        out = do_say(a.session, a.text, expect if isinstance(expect, list) else [expect])
    elif a.cmd == "truth":
        out = simlib.sim_truth(simlib.guarded_google("truth"))
    elif a.cmd == "contact":
        out = {"name": "anh Nam (đồng nghiệp)", "email": contact_address()}
    elif a.cmd == "mail":
        out = {"sent": simlib.guarded_google("sim").send_mail([contact_address()], a.subject, a.body)}
    elif a.cmd == "turns":
        out = simlib.read_jsonl(turns_file())
    elif a.cmd == "bugs":
        out = [{k: x[k] for k in ("id", "status", "severity", "area", "key", "title", "count")} for x in bugs.load()]
    elif a.cmd == "coverage":
        out = coverage()
    else:
        out = record_bug(a)
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    try:
        main()
    except simlib.google_api.AuthError as e:
        sys.exit(f"Google: {e}")
