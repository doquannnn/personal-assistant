#!/usr/bin/env python3
"""End-to-end latency through Hermes, exactly like the app does it.

For each (prompt, thinking level): create a session, POST /api/sessions/{id}/chat/stream
with model_options.reasoning, record time to first visible token (TTFT) and to `done`,
then delete the session. Prints a table and optionally appends JSON lines.

    bench/latency.py                       # default prompt set, levels off/low/medium, 3 runs
    bench/latency.py -l off -n 5 -p "chào buổi sáng"
    bench/latency.py --jsonl bench/runs/x.jsonl --tag gemma4
    bench/latency.py -l off -n 3 -p "Ảnh này là gì?" --image photo.jpg   # photo turn, as the app sends it

A run counts as an error when the stream carries an `error` / `run.failed` event or ends
without any answer text; the exit code is 1 if any run errored (use as a pass/fail check).

Key: ~/.config/personal-assistant/api_key. Hermes: http://127.0.0.1:8642.
"""
import argparse
import base64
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


def message(prompt, image):
    """Plain text, or the app's photo shape: text part + inline data-URL image part."""
    if not image:
        return prompt
    data = pathlib.Path(image).read_bytes()
    mime = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
    url = f"data:{mime};base64,{base64.b64encode(data).decode()}"
    return [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": url}}]


def run_once(prompt, level, image=None):
    sid = f"bench-{uuid.uuid4().hex[:12]}"
    req("POST", "/api/sessions", {"id": sid, "title": "bench", "source": "api_server"}).read()
    t0 = time.time()
    ttft = None
    text = []
    event = ""
    error = ""
    try:
        resp = req("POST", f"/api/sessions/{sid}/chat/stream",
                   {"message": message(prompt, image), "model_options": model_options(level)}, sse=True)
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
                    error = str(d.get("message"))
                elif event in ("run.failed", "run.cancelled"):
                    error = error or event
                elif event == "done":
                    break
        total = time.time() - t0
    except Exception as e:  # connection dropped / HTTP error
        total, error = time.time() - t0, error or repr(e)
    finally:
        try:
            req("DELETE", f"/api/sessions/{sid}").read()
        except Exception:
            pass
    answer = "".join(text)
    if not answer.strip() and not error:
        error = "empty reply"
    return ttft or total, total, answer, error


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-l", "--levels", default="off,low,medium")
    ap.add_argument("-n", "--runs", type=int, default=3)
    ap.add_argument("-p", "--prompt", action="append", help="override prompt set (repeatable)")
    ap.add_argument("--jsonl", help="append raw results here")
    ap.add_argument("--tag", default="")
    ap.add_argument("--image", help="attach this photo to every prompt (as the app does)")
    a = ap.parse_args()
    prompts = a.prompt or PROMPTS
    errors = 0
    print(f"{'level':7s} {'prompt':42s} {'ttft':>6s} {'total med':>9s} {'total max':>9s} {'err':>3s}  answer")
    for level in a.levels.split(","):
        for p in prompts:
            rs = [run_once(p, level, a.image) for _ in range(a.runs)]
            totals = [r[1] for r in rs]
            errs = [r[3] for r in rs if r[3]]
            errors += len(errs)
            shown = rs[-1][2][:60] if not rs[-1][3] else f"[error] {rs[-1][3][:52]}"
            print(f"{level:7s} {p[:42]:42s} {statistics.median(r[0] for r in rs):6.2f} "
                  f"{statistics.median(totals):9.2f} {max(totals):9.2f} {len(errs):3d}  {shown!r}", flush=True)
            if a.jsonl:
                with open(a.jsonl, "a") as f:
                    for ttft, total, text, err in rs:
                        f.write(json.dumps({"tag": a.tag, "level": level, "prompt": p, "image": bool(a.image),
                                            "ttft": round(ttft, 3), "total": round(total, 3), "answer": text,
                                            "error": err}, ensure_ascii=False) + "\n")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
