"""Qdrant và embedder giả trong RAM cho test của memkeep: không đụng dữ liệu thật."""
import copy
import hashlib
import math


def embed(text):
    """Vector tất định, đã chuẩn hoá: văn bản giống nhau cho vector giống nhau."""
    v = [0.0] * 32
    for word in text.lower().split():
        v[int(hashlib.md5(word.encode()).hexdigest(), 16) % 32] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def point(pid, text, created="2026-11-01T00:00:00+00:00", updated=None, vector=None):
    return {"id": pid, "vector": vector or embed(text),
            "payload": {"data": text, "hash": hashlib.md5(text.encode()).hexdigest(), "user_id": "u", "agent_id": "a",
                        "created_at": created, "updated_at": updated or created, "text_lemmatized": text}}


class Crash(Exception):
    """Giả lập tắt máy giữa chừng: không phải OSError nên không bị nuốt."""


class FakeQdrant:
    def __init__(self, points=()):
        self.points = {str(p["id"]): copy.deepcopy(p) for p in points}
        self.snapshots = {}
        self.collections = {}
        self.crash_on = None    # "upsert" / "delete": ném Crash một lần, trước khi thực hiện
        self.fail_snapshot = False
        self.corrupt_snapshot = False
        self.writes = []        # mọi lệnh ghi, để test "job không đổi dữ liệu"

    def _maybe_crash(self, what):
        if self.crash_on == what:
            self.crash_on = None
            raise Crash(what)

    def scroll(self, with_vector=False):
        out = copy.deepcopy(list(self.points.values()))
        if not with_vector:
            for p in out:
                p.pop("vector", None)
        return out

    def get(self, ids):
        return [copy.deepcopy(self.points[str(i)]) for i in ids if str(i) in self.points]

    def upsert(self, points):
        if points:
            self._maybe_crash("upsert")
            self.writes.append(("upsert", [str(p["id"]) for p in points]))
        for p in points:
            self.points[str(p["id"])] = copy.deepcopy(p)

    def delete(self, ids):
        if ids:
            self._maybe_crash("delete")
            self.writes.append(("delete", [str(i) for i in ids]))
        for i in ids:
            self.points.pop(str(i), None)

    def search(self, vector, limit, min_score):
        hits = []
        for p in self.points.values():
            score = sum(x * y for x, y in zip(vector, p["vector"]))
            if score >= min_score:
                hits.append({"id": p["id"], "score": score, "payload": copy.deepcopy(p["payload"])})
        return sorted(hits, key=lambda h: -h["score"])[:limit]

    def create_snapshot(self):
        if self.fail_snapshot:
            raise OSError("snapshot failed")
        name = f"snap-{len(self.snapshots)}"
        self.snapshots[name] = copy.deepcopy(self.points)
        return name

    def recover_snapshot(self, name, target):
        pts = copy.deepcopy(self.snapshots[name])
        if self.corrupt_snapshot:
            for p in pts.values():
                p["payload"]["data"] = "hỏng"
        self.collections[target] = pts

    def points_of(self, collection):
        return copy.deepcopy(list(self.collections[collection].values()))

    def drop(self, collection):
        self.collections.pop(collection, None)
