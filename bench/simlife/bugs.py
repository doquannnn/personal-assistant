#!/usr/bin/env python3
"""The bug ledger: bugs.jsonl (one row per bug) and the readable BUGS.md generated from it.

    bugs.py list [open]            show the ledger
    bugs.py status SIM-003 fixed   open | fixed | wontfix | duplicate (a fixed bug seen again reopens as regressed)
"""
import contextlib
import fcntl
import hashlib
import json
import os
import pathlib
import re
import sys
import time

DATA = pathlib.Path(os.environ.get("SIM_DATA", pathlib.Path.home() / ".local/share/pa-simlife"))
SEVERITY = ("high", "medium", "low")
LABEL = {"high": "Nghiêm trọng", "medium": "Trung bình", "low": "Nhẹ"}
ACTIVE = ("open", "regressed")


def fingerprint(area, key):
    norm = re.sub(r"\d+", "#", re.sub(r"\s+", " ", f"{area}:{key}".casefold())).strip()
    return hashlib.sha256(norm.encode()).hexdigest()[:16]


@contextlib.contextmanager
def _locked(data):
    data.mkdir(parents=True, exist_ok=True)
    with open(data / "bugs.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def load(data=None):
    try:
        text = ((data or DATA) / "bugs.jsonl").read_text(encoding="utf-8")
    except OSError:
        return []
    return [json.loads(x) for x in text.splitlines() if x.strip()]


def _save(bugs, data):
    tmp = data / "bugs.jsonl.tmp"
    tmp.write_text("".join(json.dumps(b, ensure_ascii=False) + "\n" for b in bugs), encoding="utf-8")
    tmp.replace(data / "bugs.jsonl")
    tmp = data / "BUGS.md.tmp"
    tmp.write_text(render(bugs), encoding="utf-8")
    tmp.replace(data / "BUGS.md")


def add(finding, day, data=None, clock=time.time):
    """Record a finding. Returns (bug, "new" | "seen" | "regressed")."""
    data = data or DATA
    fp = fingerprint(finding["area"], finding["key"])
    with _locked(data):
        bugs = load(data)
        bug = next((b for b in bugs if b["fingerprint"] == fp), None)
        ev = {"day": day, "session": finding.get("session"), "turn": finding.get("turn"),
              "evidence": str(finding.get("evidence", ""))[:600]}
        if bug is None:
            n = max((int(b["id"][4:]) for b in bugs), default=0) + 1
            bug = {"id": f"SIM-{n:03d}", "fingerprint": fp, "status": "open", "severity": finding["severity"],
                   "area": finding["area"], "key": finding["key"], "title": finding["title"], "source": finding["source"],
                   "steps": finding.get("steps", ""), "first_seen": day, "last_seen": day, "count": 1,
                   "new_on": day, "regressed_on": None, "created": round(clock()), "examples": [ev]}
            bugs.append(bug)
            state = "new"
        else:
            state = "seen"
            if bug["status"] == "fixed":
                bug["status"], bug["regressed_on"] = "regressed", day
                state = "regressed"
            bug["count"] += 1
            bug["last_seen"] = day
            if SEVERITY.index(finding["severity"]) < SEVERITY.index(bug["severity"]):
                bug["severity"] = finding["severity"]
            bug["examples"] = (bug["examples"] + [ev])[-3:]
        _save(bugs, data)
        return bug, state


def set_status(bug_id, status, data=None):
    data = data or DATA
    if status not in ("open", "fixed", "wontfix", "duplicate"):
        raise ValueError(status)
    with _locked(data):
        bugs = load(data)
        bug = next((b for b in bugs if b["id"] == bug_id.upper()), None)
        if bug is None:
            raise KeyError(bug_id)
        bug["status"] = status
        _save(bugs, data)
        return bug


def render(bugs):
    active = sorted((b for b in bugs if b["status"] in ACTIVE), key=lambda b: (SEVERITY.index(b["severity"]), b["id"]))
    rest = [b for b in bugs if b["status"] not in ACTIVE]
    out = ["# Sổ bug của simlife", "",
           f"Đang mở: {len(active)}. Đã xử lý: {len(rest)}. File này sinh tự động, đổi trạng thái bằng `bugs.py status`.", ""]
    for b in active + rest:
        out += [f"## {b['id']} · {LABEL[b['severity']]} · {b['title']}", "",
                f"- Trạng thái: {b['status']} · Mảng: {b['area']} · Nguồn: {b['source']}",
                f"- Gặp {b['count']} lần, lần đầu {b['first_seen']}, lần cuối {b['last_seen']}"]
        if b.get("steps"):
            out += [f"- Tái hiện: {b['steps']}"]
        for e in b["examples"][-2:]:
            out += [f"- Bằng chứng ({e['day']}, phiên `{e.get('session')}`, lượt {e.get('turn')}): {e['evidence']}"]
        out.append("")
    return "\n".join(out)


def main(argv):
    if len(argv) >= 3 and argv[0] == "status":
        print(set_status(argv[1], argv[2])["id"], argv[2])
    elif argv and argv[0] == "list":
        for b in load():
            if len(argv) == 1 or b["status"] in ACTIVE:
                print(f"{b['id']} [{b['status']}] {b['severity']} {b['area']}: {b['title']} (x{b['count']})")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
