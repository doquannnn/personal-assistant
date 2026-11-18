#!/usr/bin/env python3
"""Chấm job dọn ký ức trên bộ thử có đáp án (bench/memclean/dataset.py).

Chạy trên stack bench `pa-membench`: qdrant 127.0.0.1:6333 (collection riêng), bge-m3 của Ollama
127.0.0.1:11434. LLM đi qua lane /bg của llm-proxy nên nhường chat. Không đụng collection `hermes`.

    bench/memprov/dcb up -d qdrant ollama
    python3 bench/memclean/run.py [--label tên-lần-chạy]

Kết quả: ~/.local/share/pa-membench/memclean/<nhãn>.json
"""
import argparse
import json
import pathlib
import sys
import tempfile
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "infra/memkeep"))
sys.path.insert(0, str(ROOT / "bench/memclean"))
import dataset  # noqa: E402
from keeper import Embedder, Keeper, Qdrant, md5  # noqa: E402
import scan as scanmod  # noqa: E402
from scan import Llm, Scanner  # noqa: E402

BASE = "http://127.0.0.1:6333"
COLLECTION = "memclean_eval"
OUT = pathlib.Path.home() / ".local/share/pa-membench/memclean"
assert COLLECTION != "hermes"


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, json.dumps(body).encode() if body is not None else None,
                                 {"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


class Progress:
    """Thanh tiến độ trên terminal (CLAUDE.md: việc nền dài phải in %)."""

    def __init__(self, llm, total):
        self.llm, self.total, self.done, self.t0 = llm, total, 0, time.time()

    def ready(self, quiet=0):
        return True  # /bg của llm-proxy tự chờ chat rảnh

    def __call__(self, *a, **kw):
        out = self.llm(*a, **kw)
        self.done += 1
        pct = min(100, 100 * self.done // max(1, self.total))
        left = (time.time() - self.t0) / self.done * max(0, self.total - self.done) / 60
        bar = "#" * (pct // 10)
        print(f"\r[{bar:-<10}] {pct}% {self.done}/{self.total} · còn ~{left:.0f} phút ", end="", file=sys.stderr, flush=True)
        return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--label", default=time.strftime("%Y%m%d-%H%M"))
    args = ap.parse_args()

    embed = Embedder("http://127.0.0.1:11434")
    mems = dataset.memories()
    try:
        call("DELETE", f"/collections/{COLLECTION}")
    except OSError as e:
        sys.exit(f"Không tới được qdrant của pa-membench ({e}). Chạy: bench/memprov/dcb up -d qdrant ollama")
    call("PUT", f"/collections/{COLLECTION}", {"vectors": {"size": 1024, "distance": "Cosine"}})
    q = Qdrant(BASE, COLLECTION)
    print(f"Nạp {len(mems)} ký ức thử…", flush=True)
    q.upsert([{"id": i, "vector": embed(text), "payload": {
        "data": text, "hash": md5(text), "user_id": "bench", "created_at": "2026-11-01T00:00:00+00:00",
        "updated_at": "2026-11-01T00:00:00+00:00"}} for i, text, _ in mems])

    now = [time.time()]
    with tempfile.TemporaryDirectory() as d:
        k = Keeper(d, q, embed, clock=lambda: now[0])
        llm = Progress(Llm("http://127.0.0.1:8080"), len(mems))
        s = Scanner(k, llm, clock=lambda: now[0])
        before = {str(p["id"]): p["payload"] for p in q.scroll()}
        t0 = time.time()
        scans, stats = 0, []
        while True:                     # mỗi lần quét tối đa MAX_ITEMS nhóm: quét tới khi hết việc
            s.request()
            result = s.tick()
            scans += 1
            row = k.db.execute("SELECT stats FROM scans ORDER BY started_at DESC LIMIT 1").fetchone()
            stats.append(json.loads(row["stats"]))
            if result != "done" or stats[-1]["items"] == 0 or scans >= 8:
                break
            now[0] += 86401
        seconds = time.time() - t0
        print(file=sys.stderr)
        proposals = k.list_proposals()
        after = {str(p["id"]): p["payload"] for p in q.scroll()}

    report = dataset.score(mems, proposals)
    report |= {"label": args.label, "memories": len(mems), "scans": scans, "seconds": round(seconds),
               "llm_calls": sum(x["llm_calls"] for x in stats), "errors": sum(x["errors"] for x in stats),
               "prompt_tokens": sum(x["prompt_tokens"] for x in stats),
               "completion_tokens": sum(x["completion_tokens"] for x in stats),
               "llm_ms_per_call": round(sum(x["llm_ms"] for x in stats) / max(1, sum(x["llm_calls"] for x in stats))),
               "data_unchanged": before == after,
               "pair_min": scanmod.PAIR_MIN}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f"{args.label}.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    call("DELETE", f"/collections/{COLLECTION}")
    print(json.dumps({k: v for k, v in report.items() if k != "wrong"}, ensure_ascii=False, indent=1))
    for w in report["wrong"]:
        print("SAI:", w["type"], w["labels"])


if __name__ == "__main__":
    main()
