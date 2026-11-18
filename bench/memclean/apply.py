"""Dọn collection của một lượt bench/memprov (cờ --clean của suite.py): quét rồi duyệt mọi đề xuất.

Chỉ dùng trên qdrant của stack bench. Bench không có người bấm duyệt nên mâu thuẫn được giải bằng cách giữ
bản lưu sau cùng; trong app người dùng tự chọn.
"""
import pathlib
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "infra/memkeep"))
from keeper import Embedder, Gone, Keeper, Qdrant, Stale  # noqa: E402
from scan import Llm, Scanner  # noqa: E402

QDRANT = "http://127.0.0.1:6333"
EMBED = "http://127.0.0.1:11434"
LLM = "http://127.0.0.1:8080"


class BenchLlm(Llm):
    def ready(self, quiet=0):
        return True  # bench đang đợi ở bước này; /bg của llm-proxy vẫn nhường chat của app


def clean(collection):
    """Quét + duyệt hết. Trả về số liệu và các cặp (loại, nội dung bị bỏ) để ghi vào log bench."""
    if collection == "hermes":
        raise ValueError("không chạy trên collection của app")
    q = Qdrant(QDRANT, collection)
    t0 = time.time()
    with tempfile.TemporaryDirectory() as d:
        now = [time.time()]
        k = Keeper(d, q, Embedder(EMBED), clock=lambda: now[0])
        s = Scanner(k, BenchLlm(LLM), clock=lambda: now[0])
        for _ in range(8):
            s.request()
            if s.tick() != "done":
                break
            row = k.db.execute("SELECT work, stats FROM scans ORDER BY started_at DESC LIMIT 1").fetchone()
            if '"items": 0' in row["stats"]:
                break
            now[0] += 86401
        applied, dropped = {}, []
        for p in k.list_proposals():
            keep = None
            if p["type"] == "conflict":
                keep = max(p["members"], key=lambda m: m.get("created_at") or "")["id"]
            try:
                k.approve(p["id"], p["fingerprint"], keep)
            except (Stale, Gone):  # ký ức đã bị đề xuất trước đó trong đợt này bỏ đi
                continue
            applied[p["type"]] = applied.get(p["type"], 0) + 1
            kept = {keep, p["keep_id"]}
            dropped += [(p["type"], m["text"]) for m in p["members"] if m["id"] not in kept or p["merged_text"]]
    return {"applied": applied, "dropped": dropped, "secs": round(time.time() - t0, 1), "left": len(q.scroll())}
