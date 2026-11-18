#!/usr/bin/env python3
"""Thử memkeep với qdrant THẬT của stack bench `pa-membench` (127.0.0.1:6333), collection riêng.

Không đụng collection `hermes` của app: script từ chối chạy nếu tên collection là `hermes`.

    bench/memprov/dcb up -d qdrant
    python3 bench/memclean/integration.py
"""
import json
import pathlib
import sys
import tempfile
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "infra/memkeep"))
import fakes  # noqa: E402
from keeper import RESTORE_CHECK, Keeper, Qdrant, member_of  # noqa: E402

BASE = "http://127.0.0.1:6333"
COLLECTION = "memclean_it"
assert COLLECTION != "hermes"


def call(method, path, body=None):
    req = urllib.request.Request(BASE + path, json.dumps(body).encode() if body is not None else None,
                                 {"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name, flush=True)
    if not ok:
        sys.exit(1)


def main():
    try:
        call("DELETE", f"/collections/{COLLECTION}")
    except urllib.error.URLError as e:
        sys.exit(f"Không tới được qdrant của pa-membench ({e}). Chạy: bench/memprov/dcb up -d qdrant")
    call("PUT", f"/collections/{COLLECTION}", {"vectors": {"size": 32, "distance": "Cosine"}})
    ids = {"a": "00000000-0000-4000-8000-00000000000a", "b": "00000000-0000-4000-8000-00000000000b",
           "c": "00000000-0000-4000-8000-00000000000c"}
    q = Qdrant(BASE, COLLECTION)
    q.upsert([fakes.point(ids["a"], "Người dùng sống ở Thủ Đức"), fakes.point(ids["b"], "Người dùng nuôi một con chó"),
              fakes.point(ids["c"], "Người dùng hiện sống ở Thủ Đức")])
    live = lambda: {str(p["id"]): p for p in q.scroll(with_vector=True)}
    before = live()
    query = before[ids["a"]]["vector"]
    rank = lambda: [(str(h["id"]), round(h["score"], 6)) for h in q.search(query, 3, 0)]
    ranked = rank()

    with tempfile.TemporaryDirectory() as d:
        k = Keeper(d, q, fakes.embed)
        k.ensure_snapshot()
        check("snapshot khôi phục được sang collection riêng và khớp từng điểm", k.meta("snapshot") is not None)
        names = [c["name"] for c in call("GET", "/collections")["result"]["collections"]]
        check("collection thử đã được dọn", RESTORE_CHECK not in names)

        k.delete_memory(ids["a"], member_of(before[ids["a"]])["hash"])
        check("xoá mềm: ký ức rời qdrant", ids["a"] not in live())
        k.restore(k.list_trash()[0]["id"])
        now = live()
        check("khôi phục: payload giữ nguyên", now[ids["a"]]["payload"] == before[ids["a"]]["payload"])
        check("khôi phục: vector giữ nguyên", now[ids["a"]]["vector"] == before[ids["a"]]["vector"])
        check("khôi phục: thứ hạng tìm kiếm như trước", rank() == ranked)

        members = [member_of(before[ids["a"]]), member_of(before[ids["c"]])]
        pid = k.add_proposal("duplicate", members, "trùng", [ids["a"], ids["c"]], keep_id=ids["c"],
                             merged_text="Người dùng hiện sống ở Thủ Đức")
        k.approve(pid, k.list_proposals()[0]["fingerprint"])
        now = live()
        check("gộp: còn bản gộp và ký ức không liên quan", len(now) == 2 and ids["a"] not in now and ids["c"] not in now)
        k.restore(k.list_trash()[0]["id"])
        now = live()
        check("hoàn tác gộp: đúng các ký ức gốc", set(now) == set(ids.values()))
        check("hoàn tác gộp: nội dung và vector như cũ", all(
            now[i]["payload"] == before[i]["payload"] and now[i]["vector"] == before[i]["vector"] for i in now))
        check("hoàn tác gộp: thứ hạng tìm kiếm như trước", rank() == ranked)

    for s in call("GET", f"/collections/{COLLECTION}/snapshots")["result"]:
        call("DELETE", f"/collections/{COLLECTION}/snapshots/{s['name']}")
    call("DELETE", f"/collections/{COLLECTION}")
    print("Tất cả đều qua (collection thử đã xoá).")


if __name__ == "__main__":
    main()
