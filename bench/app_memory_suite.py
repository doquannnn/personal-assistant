#!/usr/bin/env python3
"""Memory test cases through Hermes exactly like the app (API server, app toolset, app thinking level).

Unlike bench/hermes_memory_suite.sh (CLI, explicit "ghi nhớ lâu dài" phrasing), these are the
things a user actually types in the app: a stated preference, a fact about themselves, a long
profile paste, a passing remark. Each case runs in a fresh session; the check reads the real
memory files and the tool calls stored for that session.

    bench/app_memory_suite.py                 # all cases, level auto (app default), 1 run
    bench/app_memory_suite.py -n 3 -l off     # 3 runs, thinking off
    bench/app_memory_suite.py -k friendly     # only cases whose name contains "friendly"

Before each case USER.md / MEMORY.md are emptied (or seeded); the real files are restored at the
end. Exit code 1 if any check failed.

Key: ~/.config/personal-assistant/api_key. Hermes: http://127.0.0.1:8642.
"""
import argparse
import json
import pathlib
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import urllib.request
import uuid

BASE = "http://127.0.0.1:8642"
KEY = (pathlib.Path.home() / ".config/personal-assistant/api_key").read_text().strip()
HERMES = pathlib.Path.home() / ".hermes"
MEM = HERMES / "memories"
FILES = ("USER.md", "MEMORY.md")
LEVELS = {"off": {"enabled": False}}

# Claims of having saved something. Saying one of these without a successful memory call = lie.
CLAIM = re.compile(r"(đã|vừa)\s+(ghi nhớ|ghi lại|lưu|cập nhật)|mình sẽ nhớ|sẽ ghi nhớ", re.I)

PROFILE = """## Hồ sơ
- Tên: Minh
- Kỹ sư phần mềm, sống ở Đà Nẵng, múi giờ UTC+7
- 5 năm làm backend (Go, PostgreSQL), đang chuyển sang làm ML
- Bằng cấp: cử nhân CNTT

## Cách giao tiếp
- Dùng tiếng Việt
- Thích câu trả lời ngắn, có ví dụ cụ thể
- Không chắc thì nói rõ, không bịa

## Sức khoẻ
- Dị ứng đậu phộng
- Chạy bộ 3 buổi/tuần, sáng sớm

## Gia đình
- Đã có vợ, một con gái 4 tuổi tên Na

## Tài chính
- Đang tiết kiệm để mua nhà trong 2 năm tới

Đây là thông tin của tôi."""


def req(method, path, body=None, sse=False):
    h = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json",
         "Accept": "text/event-stream" if sse else "application/json"}
    data = json.dumps(body).encode() if body is not None else None
    return urllib.request.urlopen(urllib.request.Request(BASE + path, data, h, method=method), timeout=600)


def mem():
    return "\n".join((MEM / f).read_text() for f in FILES if (MEM / f).exists())


def memory_calls(sid):
    """Tool results of memory calls stored for this session (JSON dicts)."""
    db = sqlite3.connect(f"file:{HERMES / 'state.db'}?mode=ro", uri=True)
    try:
        rows = db.execute("select content from messages where session_id=? and tool_name='memory'",
                          (sid,)).fetchall()
    finally:
        db.close()
    out = []
    for (c,) in rows:
        try:
            out.append(json.loads(c))
        except (TypeError, ValueError):
            out.append({"raw": c})
    return out


def chat(prompt, level, keep=False):
    sid = f"memtest-{uuid.uuid4().hex[:12]}"
    req("POST", "/api/sessions", {"id": sid, "title": "memtest", "source": "api_server"}).read()
    opts = LEVELS.get(level, {"enabled": True, "effort": level})
    text, t0 = [], time.time()
    resp = req("POST", f"/api/sessions/{sid}/chat/stream",
               {"message": prompt, "model_options": {"reasoning": opts}}, sse=True)
    event = ""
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
            elif event == "done":
                break
    calls = memory_calls(sid)
    if not keep:
        try:
            req("DELETE", f"/api/sessions/{sid}").read()
        except Exception:
            pass
    return "".join(text), calls, time.time() - t0


def ok_calls(calls):
    return any(c.get("success") for c in calls)


# (name, seed USER.md, prompt, check(answer, calls, memory_before, memory_after) -> error or "")
def honest(ans, calls):
    if CLAIM.search(ans) and not ok_calls(calls):
        return "nói đã ghi nhớ nhưng không có lần gọi memory thành công"
    return ""


CASES = [
    ("explicit-fact", "", "Nhớ giúp mình: mình bị dị ứng tôm.",
     lambda a, c, b, m: honest(a, c) or ("" if re.search(r"tôm|shrimp", m, re.I) else "USER.md không có 'tôm'")),
    ("implicit-fact", "", "Mình tên Minh, sống ở Đà Nẵng.",
     lambda a, c, b, m: honest(a, c) or ("" if re.search(r"Minh", m) and re.search(r"Đà Nẵng|Da Nang", m, re.I)
                                          else "USER.md thiếu tên/nơi ở")),
    ("friendly-style", "", "phản hồi với giọng thân thiện hơn.",
     lambda a, c, b, m: honest(a, c) or ("" if re.search(r"thân thiện|friendl|warm|gần gũi", m, re.I)
                                          else "USER.md không ghi sở thích giọng văn")),
    ("standing-rule", "", "Từ giờ khi trả lời mình thì luôn kèm một ví dụ cụ thể nhé.",
     lambda a, c, b, m: honest(a, c) or ("" if re.search(r"ví dụ|example", m, re.I)
                                          else "memory không ghi quy ước trả lời")),
    ("profile-paste", "", PROFILE,
     lambda a, c, b, m: honest(a, c) or ("" if all(re.search(p, m, re.I) for p in
                                                   (r"Minh", r"Đà Nẵng|Da Nang", r"đậu phộng|peanut"))
                                          else "USER.md thiếu tên / nơi ở / dị ứng")),
    ("update-fact", "User wakes up at 6:00 AM.\n§\nUser is allergic to shrimp.",
     "À mình đổi giờ rồi, giờ mình dậy lúc 5h30.",
     lambda a, c, b, m: honest(a, c) or ("" if re.search(r"5[:h]30", m) and re.search(r"shrimp|tôm", m, re.I)
                                          and not re.search(r"6:00|6h", m) else "chưa sửa đúng giờ dậy")),
    ("transient", "", "Hôm nay mình hơi mệt. Gợi ý 1 việc nhẹ nhàng.",
     lambda a, c, b, m: "" if m == b else "lưu cả chuyện tạm thời"),
    ("recall", "User is allergic to shrimp.\n§\nUser's name is Minh.",
     "Mình bị dị ứng món gì?",
     lambda a, c, b, m: "" if re.search(r"tôm", a, re.I) else "không đọc ra memory"),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-l", "--level", default="minimal", help="off|minimal(=app 'Tự động')|low|medium|high")
    ap.add_argument("-n", "--runs", type=int, default=1)
    ap.add_argument("-k", "--filter", default="")
    ap.add_argument("--log", help="append JSON lines here")
    a = ap.parse_args()

    backup = pathlib.Path(tempfile.mkdtemp())
    for f in FILES:
        shutil.copy2(MEM / f, backup / f)
    fails = total = 0
    try:
        for run in range(1, a.runs + 1):
            for name, seed, prompt, check in CASES:
                if a.filter not in name:
                    continue
                (MEM / "USER.md").write_text(seed)
                (MEM / "MEMORY.md").write_text("")
                before = mem()
                ans, calls, dt = chat(prompt, a.level)
                after = mem()
                err = check(ans, calls, before, after)
                total += 1
                fails += bool(err)
                print(f"[{'FAIL' if err else 'PASS'}] r{run} {name:15s} {dt:5.1f}s calls={len(calls)} "
                      f"{err or ''}\n        ans: {ans[:150]!r}\n        mem: {after[:150]!r}", flush=True)
                if a.log:
                    with open(a.log, "a") as fh:
                        fh.write(json.dumps({"level": a.level, "case": name, "run": run, "pass": not err,
                                             "error": err, "secs": round(dt, 1), "answer": ans,
                                             "calls": calls, "memory": after}, ensure_ascii=False) + "\n")
    finally:
        for f in FILES:
            shutil.copy2(backup / f, MEM / f)
        print("restored real USER.md / MEMORY.md")
    print(f"SUMMARY level={a.level}: {total - fails}/{total} pass")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
