#!/usr/bin/env python3
"""End-to-end latency through Hermes, exactly like the app does it.

For each (prompt, thinking level): create a session, POST /api/sessions/{id}/chat/stream
with model_options.reasoning, record time to first visible token (TTFT) and to `done`,
then delete the session. Prints a table and optionally appends JSON lines.

    bench/latency.py                       # default prompt set, levels off/low/medium, 3 runs
    bench/latency.py -l off -n 5 -p "chào buổi sáng"
    bench/latency.py --jsonl bench/runs/x.jsonl --tag gemma4

Key: ~/.config/personal-assistant/api_key. Hermes: http://127.0.0.1:8642.
"""
import argparse
import json
import pathlib
import statistics
import time
import urllib.request
import uuid

BASE = "http://127.0.0.1:8642"
KEY = (pathlib.Path.home() / ".config/personal-assistant/api_key").read_text().strip()

# "cơ bản" = câu chào, hỏi đáp ngắn, tính nhẩm, một tool call đơn giản.
PROMPTS = [
    "chào buổi sáng",
    "Thủ đô của Úc là gì?",
    "Giảm giá 20% rồi giảm tiếp 15% thì tổng cộng giảm bao nhiêu phần trăm?",
    "Bây giờ là mấy giờ?",
    "Viết giúp mình một câu chúc sinh nhật ngắn cho mẹ.",
]


def req(method, path, body=None, sse=False):
    h = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json",
         "Accept": "text/event-stream" if sse else "application/json"}
    data = json.dumps(body).encode() if body is not None else None
    return urllib.request.urlopen(urllib.request.Request(BASE + path, data, h, method=method), timeout=600)


def model_options(level):
    if level == "off":
        return {"reasoning": {"enabled": False}}
    return {"reasoning": {"enabled": True, "effort": level}}


def run_once(prompt, level):
    sid = f"bench-{uuid.uuid4().hex[:12]}"
    req("POST", "/api/sessions", {"id": sid, "title": "bench", "source": "api_server"}).read()
    t0 = time.time()
    ttft = None
    text = []
    event = ""
    try:
        resp = req("POST", f"/api/sessions/{sid}/chat/stream",
                   {"message": prompt, "model_options": model_options(level)}, sse=True)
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
                    ttft = ttft or time.time() - t0
                    text.append(d["delta"])
                elif event == "assistant.completed" and not text and d.get("content"):
                    ttft = ttft or time.time() - t0
                    text.append(d["content"])
                elif event == "error":
                    text.append(f"[error] {d.get('message')}")
                elif event == "done":
                    break
        total = time.time() - t0
    finally:
        try:
            req("DELETE", f"/api/sessions/{sid}").read()
        except Exception:
            pass
    return ttft or total, total, "".join(text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-l", "--levels", default="off,low,medium")
    ap.add_argument("-n", "--runs", type=int, default=3)
    ap.add_argument("-p", "--prompt", action="append", help="override prompt set (repeatable)")
    ap.add_argument("--jsonl", help="append raw results here")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()
    prompts = a.prompt or PROMPTS
    print(f"{'level':7s} {'prompt':42s} {'ttft':>6s} {'total med':>9s} {'total max':>9s}  answer")
    for level in a.levels.split(","):
        for p in prompts:
            rs = [run_once(p, level) for _ in range(a.runs)]
            totals = [r[1] for r in rs]
            print(f"{level:7s} {p[:42]:42s} {statistics.median(r[0] for r in rs):6.2f} "
                  f"{statistics.median(totals):9.2f} {max(totals):9.2f}  {rs[-1][2][:60]!r}")
            if a.jsonl:
                with open(a.jsonl, "a") as f:
                    for ttft, total, text in rs:
                        f.write(json.dumps({"tag": a.tag, "level": level, "prompt": p, "ttft": round(ttft, 3),
                                            "total": round(total, 3), "answer": text}, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
