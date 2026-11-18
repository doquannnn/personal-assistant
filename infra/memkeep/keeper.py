"""Quản lý ký ức mem0: xem, xoá mềm, khôi phục, gộp có hoàn tác, duyệt đề xuất.

Dữ liệu sống ở qdrant (collection của mem0). Thùng rác, hàng chờ duyệt và nhật ký nằm trong SQLite
(`$PA_MEMKEEP_DATA/memkeep.db`, trong ~/.hermes nên đi cùng backup).

Mọi thay đổi trên qdrant đi qua một "op": kế hoạch được ghi vào SQLite TRƯỚC, rồi mới gọi qdrant theo
thứ tự ghi trước, xoá sau. Tắt máy giữa chừng thì lần sau chạy tiếp đúng kế hoạch đó (`recover`).

Chỉ stdlib. Log và journal chỉ ghi id, loại, số đếm; nội dung ký ức chỉ nằm trong memkeep.db.
"""
import datetime as dt
import hashlib
import json
import math
import os
import pathlib
import sqlite3
import threading
import time
import unicodedata
import urllib.error
import urllib.request
import uuid

DAY = 86400
TRASH_DAYS = 30
RESTORE_CHECK = "memkeep_restore_check"
SEARCH_MIN_SCORE = 0.5
ASSISTANT_GRACE = 120  # giây: tool của trợ lý có thể đã thất bại sau khi ghi spool


class Stale(Exception):
    """Ký ức đã đổi so với lúc người dùng nhìn thấy."""


class Gone(Exception):
    """Không còn ký ức / đề xuất / mục thùng rác này."""


class BadRequest(Exception):
    pass


class SnapshotFailed(Exception):
    """Chưa có snapshot đã thử khôi phục, nên chưa được đổi dữ liệu."""


def now_iso(t=None):
    return dt.datetime.fromtimestamp(time.time() if t is None else t, dt.timezone.utc).isoformat()


def md5(text):
    return hashlib.md5(text.encode()).hexdigest()


def fold(text):
    """Chữ thường, bỏ dấu tiếng Việt: để tìm "thu duc" ra "Thủ Đức"."""
    t = unicodedata.normalize("NFD", text.lower().replace("đ", "d"))
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


class Qdrant:
    """Phần REST API của qdrant mà memkeep cần."""

    def __init__(self, base, collection):
        self.base, self.collection = base.rstrip("/"), collection

    def _call(self, method, path, body=None, timeout=60):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data, {"Content-Type": "application/json"}, method=method)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    def _c(self, suffix):
        return f"/collections/{self.collection}{suffix}"

    def scroll(self, with_vector=False):
        out, offset = [], None
        while True:
            r = self._call("POST", self._c("/points/scroll"), {
                "limit": 256, "with_payload": True, "with_vector": with_vector, "offset": offset})["result"]
            out += r["points"]
            offset = r.get("next_page_offset")
            if not offset:
                return out

    def get(self, ids):
        if not ids:
            return []
        return self._call("POST", self._c("/points"), {
            "ids": list(ids), "with_payload": True, "with_vector": True})["result"]

    def upsert(self, points):
        if points:
            self._call("PUT", self._c("/points?wait=true"), {"points": points})

    def delete(self, ids):
        if ids:
            self._call("POST", self._c("/points/delete?wait=true"), {"points": list(ids)})

    def search(self, vector, limit, min_score):
        return self._call("POST", self._c("/points/search"), {
            "vector": vector, "limit": limit, "score_threshold": min_score, "with_payload": True})["result"]

    def create_snapshot(self):
        return self._call("POST", self._c("/snapshots?wait=true"), timeout=300)["result"]["name"]

    def recover_snapshot(self, name, target):
        location = f"file:///qdrant/snapshots/{self.collection}/{name}"
        self._call("PUT", f"/collections/{target}/snapshots/recover?wait=true", {"location": location}, timeout=300)

    def points_of(self, collection):
        return Qdrant(self.base, collection).scroll(with_vector=True)

    def drop(self, collection):
        self._call("DELETE", f"/collections/{collection}")


class Embedder:
    def __init__(self, base, model="bge-m3"):
        self.base, self.model = base.rstrip("/"), model

    def __call__(self, text):
        req = urllib.request.Request(f"{self.base}/v1/embeddings",
                                     json.dumps({"model": self.model, "input": text}).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)["data"][0]["embedding"]


SCHEMA = """
CREATE TABLE IF NOT EXISTS ops(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, state TEXT NOT NULL, plan TEXT NOT NULL,
  proposal_id TEXT, at REAL NOT NULL, done_at REAL);
CREATE TABLE IF NOT EXISTS trash(
  id TEXT PRIMARY KEY, memory_id TEXT NOT NULL, hash TEXT NOT NULL, text TEXT NOT NULL,
  payload TEXT NOT NULL, vector TEXT NOT NULL, source TEXT NOT NULL, reason TEXT NOT NULL,
  op_id TEXT, deleted_at REAL NOT NULL, purge_at REAL NOT NULL, state TEXT NOT NULL, checked INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS trash_state ON trash(state, purge_at);
CREATE TABLE IF NOT EXISTS tombstones(hash TEXT PRIMARY KEY, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS proposals(
  id TEXT PRIMARY KEY, key TEXT NOT NULL UNIQUE, type TEXT NOT NULL, state TEXT NOT NULL,
  members TEXT NOT NULL, keep_id TEXT, merged_text TEXT, reason TEXT NOT NULL, evidence TEXT NOT NULL,
  fingerprint TEXT NOT NULL, scan_id TEXT, created_at REAL NOT NULL, decided_at REAL, op_id TEXT);
CREATE INDEX IF NOT EXISTS proposals_state ON proposals(state, created_at);
CREATE TABLE IF NOT EXISTS reviewed(key TEXT PRIMARY KEY, verdict TEXT NOT NULL, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS scans(
  id TEXT PRIMARY KEY, status TEXT NOT NULL, started_at REAL NOT NULL, finished_at REAL,
  work TEXT NOT NULL, cursor INTEGER NOT NULL DEFAULT 0, stats TEXT NOT NULL DEFAULT '{}');
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
"""


def member_of(point):
    p = point["payload"]
    return {"id": str(point["id"]), "text": p.get("data", ""), "hash": p.get("hash") or md5(p.get("data", "")),
            "created_at": p.get("created_at"), "updated_at": p.get("updated_at")}


def proposal_key(kind, members):
    return kind + ":" + ",".join(sorted(f"{m['id']}:{m['hash']}" for m in members))


def fingerprint(kind, members, keep_id, merged_text):
    raw = json.dumps([kind, sorted((m["id"], m["hash"], m.get("updated_at")) for m in members), keep_id, merged_text],
                     ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


class Keeper:
    def __init__(self, data_dir, qdrant, embed, clock=time.time):
        self.dir = pathlib.Path(data_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "spool").mkdir(exist_ok=True)
        self.q, self.embed, self.clock = qdrant, embed, clock
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.dir / "memkeep.db", check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")  # mất điện không được mất kế hoạch đã ghi
        self.db.executescript(SCHEMA)
        os.chmod(self.dir / "memkeep.db", 0o600)

    # --- nhật ký (không chứa nội dung ký ức) -----------------------------------------------------

    def event(self, kind, **fields):
        line = json.dumps({"t": round(self.clock(), 1), "event": kind, **fields}, ensure_ascii=False)
        with open(self.dir / "journal.jsonl", "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def tx(self, fn):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                out = fn()
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            self.db.execute("COMMIT")
            return out

    def meta(self, key):
        row = self.db.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
        return row["v"] if row else None

    def set_meta(self, key, value):
        self.db.execute("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (key, value))

    # --- xem ------------------------------------------------------------------------------------

    def list_memories(self, query="", limit=500):
        points = [member_of(p) | {"channel": p["payload"].get("channel")} for p in self.q.scroll()]
        points.sort(key=lambda m: m.get("created_at") or "", reverse=True)
        q = fold(query.strip())
        if not q:
            return points[:limit]
        hits = [m for m in points if q in fold(m["text"])]
        seen = {m["id"] for m in hits}
        try:
            by_id = {m["id"]: m for m in points}
            for r in self.q.search(self.embed(query), 20, SEARCH_MIN_SCORE):
                rid = str(r["id"])
                if rid in by_id and rid not in seen:
                    hits.append(by_id[rid])
                    seen.add(rid)
        except (OSError, ValueError, KeyError):  # embed tắt: vẫn còn tìm theo chữ
            pass
        return hits[:limit]

    def list_trash(self):
        now = self.clock()
        rows = self.db.execute("SELECT * FROM trash WHERE state='trashed' ORDER BY deleted_at DESC").fetchall()
        return [{"id": r["id"], "memory_id": r["memory_id"], "text": r["text"], "source": r["source"],
                 "reason": r["reason"], "deleted_at": r["deleted_at"], "op_id": r["op_id"],
                 "merged": self._is_merge(r["op_id"]),
                 "days_left": max(0, math.ceil((r["purge_at"] - now) / DAY))} for r in rows]

    def _is_merge(self, op_id):
        row = self.db.execute("SELECT kind FROM ops WHERE id=?", (op_id,)).fetchone() if op_id else None
        return bool(row and row["kind"] == "merge")

    def list_proposals(self):
        rows = self.db.execute("SELECT * FROM proposals WHERE state='pending' ORDER BY created_at DESC").fetchall()
        return [{"id": r["id"], "type": r["type"], "members": json.loads(r["members"]), "keep_id": r["keep_id"],
                 "merged_text": r["merged_text"], "reason": r["reason"], "evidence": json.loads(r["evidence"]),
                 "fingerprint": r["fingerprint"], "created_at": r["created_at"]} for r in rows]

    def status(self):
        row = self.db.execute("SELECT * FROM scans ORDER BY started_at DESC LIMIT 1").fetchone()
        done = self.db.execute("SELECT MAX(finished_at) m FROM scans WHERE status='done'").fetchone()["m"]
        n = lambda sql: self.db.execute(sql).fetchone()[0]
        return {"pending": n("SELECT COUNT(*) FROM proposals WHERE state='pending'"),
                "trash": n("SELECT COUNT(*) FROM trash WHERE state='trashed'"),
                "last_scan_done": done, "scan_status": row["status"] if row else None,
                "snapshot_ok": self.meta("snapshot") is not None}

    # --- snapshot trước lần đổi dữ liệu đầu tiên ----------------------------------------------------

    def ensure_snapshot(self):
        """Lần đầu: chụp snapshot, khôi phục sang collection riêng, so từng điểm. Lỗi thì không cho đổi."""
        if self.meta("snapshot"):
            return
        try:
            before = {str(p["id"]): p for p in self.q.scroll(with_vector=True)}
            name = self.q.create_snapshot()
            self.q.recover_snapshot(name, RESTORE_CHECK)
            try:
                got = {str(p["id"]): p for p in self.q.points_of(RESTORE_CHECK)}
            finally:
                self.q.drop(RESTORE_CHECK)
        except (OSError, ValueError, KeyError) as e:
            self.event("snapshot_failed", error=type(e).__name__)
            raise SnapshotFailed(type(e).__name__) from e
        bad = [i for i, p in before.items() if i not in got or got[i]["payload"] != p["payload"]
               or not _same_vector(got[i]["vector"], p["vector"])]
        if bad:
            self.event("snapshot_failed", error="mismatch", points=len(bad))
            raise SnapshotFailed("mismatch")
        self.tx(lambda: self.set_meta("snapshot", json.dumps({"name": name, "points": len(before), "at": self.clock()})))
        self.event("snapshot_ok", points=len(before))

    # --- op: kế hoạch ghi trước, chạy lại được -------------------------------------------------------

    def _trash_row(self, point, source, reason, op_id, state="pending"):
        m = member_of(point)
        now = self.clock()
        tid = uuid.uuid4().hex
        self.db.execute(
            "INSERT INTO trash(id,memory_id,hash,text,payload,vector,source,reason,op_id,deleted_at,purge_at,state)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (tid, m["id"], m["hash"], m["text"], json.dumps(point["payload"], ensure_ascii=False),
             json.dumps(point["vector"]), source, reason, op_id, now, now + TRASH_DAYS * DAY, state))
        return tid

    def _start_op(self, kind, plan, proposal_id=None):
        op_id = plan["op_id"]
        self.db.execute("INSERT INTO ops(id,kind,state,plan,proposal_id,at) VALUES(?,?,'planned',?,?,?)",
                        (op_id, kind, json.dumps(plan, ensure_ascii=False), proposal_id, self.clock()))
        return op_id

    def _run_op(self, op_id):
        row = self.db.execute("SELECT * FROM ops WHERE id=?", (op_id,)).fetchone()
        plan = json.loads(row["plan"])
        live = {str(p["id"]): p for p in self.q.get(list(plan.get("expect", {})))}
        changed = [i for i, h in plan.get("expect", {}).items() if i in live and member_of(live[i])["hash"] != h]
        if changed:  # chạy lại sau khi ngắt mà ký ức đã đổi: không đụng vào
            self.tx(lambda: self._abort_op(op_id))
            raise Stale(changed[0])
        self.q.upsert(plan.get("upsert", []))
        self.q.delete(plan.get("delete", []))
        def finish():
            self.db.execute("UPDATE trash SET state='trashed' WHERE op_id=? AND state='pending'", (op_id,))
            for tid in plan.get("restore", []):
                self.db.execute("DELETE FROM trash WHERE id=?", (tid,))
            # Bỏ nội dung khỏi kế hoạch đã xong: quá 30 ngày chỉ còn trong thùng rác là hết.
            keep = {"merged_id": plan["merged_id"]} if plan.get("merged_id") else {}
            self.db.execute("UPDATE ops SET state='done', done_at=?, plan=? WHERE id=?",
                            (self.clock(), json.dumps(keep), op_id))
        self.tx(finish)

    def _abort_op(self, op_id):
        self.db.execute("DELETE FROM trash WHERE op_id=? AND state='pending'", (op_id,))
        self.db.execute("UPDATE ops SET state='aborted', done_at=?, plan='{}' WHERE id=?", (self.clock(), op_id))

    def recover(self):
        """Chạy tiếp các op bị ngắt. Qdrant chưa lên thì để lần sau."""
        with self.lock:
            for row in self.db.execute("SELECT id FROM ops WHERE state='planned' ORDER BY at").fetchall():
                try:
                    self._run_op(row["id"])
                    self.event("op_recovered", op=row["id"])
                except Stale:
                    self.event("op_aborted", op=row["id"])
                except (OSError, ValueError, KeyError):
                    return

    def _remove(self, kind, points, source, reason, proposal_id=None, upsert=(), merged_id=None):
        op_id = uuid.uuid4().hex
        def plan_it():
            for p in points:
                self._trash_row(p, source, reason, op_id)
            self._start_op(kind, {"op_id": op_id, "upsert": list(upsert), "delete": [str(p["id"]) for p in points],
                                  "expect": {str(p["id"]): member_of(p)["hash"] for p in points},
                                  "merged_id": merged_id}, proposal_id)
        self.tx(plan_it)
        self._run_op(op_id)
        return op_id

    # --- xoá, khôi phục ---------------------------------------------------------------------------

    def delete_memory(self, memory_id, expected_hash):
        """Người dùng bấm xoá: chỉ xoá đúng phiên bản họ đang thấy."""
        with self.lock:
            self.ensure_snapshot()
            pts = self.q.get([memory_id])
            if not pts:
                raise Gone(memory_id)
            if member_of(pts[0])["hash"] != expected_hash:
                raise Stale(memory_id)
            op = self._remove("delete", pts, "user", "user_delete")
            self.event("delete", op=op, memory=memory_id, source="user")
            return op

    def restore(self, trash_id):
        with self.lock:
            row = self.db.execute("SELECT * FROM trash WHERE id=? AND state='trashed'", (trash_id,)).fetchone()
            if not row:
                raise Gone(trash_id)
            if self._is_merge(row["op_id"]):
                return self.undo_merge(row["op_id"])
            return self._restore_rows([row], "restore")

    def undo_merge(self, op_id):
        with self.lock:
            op = self.db.execute("SELECT * FROM ops WHERE id=? AND kind='merge' AND state='done'", (op_id,)).fetchone()
            rows = self.db.execute("SELECT * FROM trash WHERE op_id=? AND state='trashed'", (op_id,)).fetchall()
            if not op or not rows:
                raise Gone(op_id)
            return self._restore_rows(rows, "undo_merge", drop=json.loads(op["plan"]).get("merged_id"))

    def _restore_rows(self, rows, kind, drop=None):
        """Trả lại đúng id, payload, vector cũ. Bản đang sống cùng id hoặc bản gộp vào thùng rác, không mất."""
        ids = [r["memory_id"] for r in rows]
        current = self.q.get(ids + ([drop] if drop else []))
        wanted = {r["memory_id"]: r["hash"] for r in rows}
        replaced = [p for p in current
                    if str(p["id"]) == drop or (str(p["id"]) in wanted and member_of(p)["hash"] != wanted[str(p["id"])])]
        op_id = uuid.uuid4().hex
        upsert = [{"id": r["memory_id"], "vector": json.loads(r["vector"]), "payload": json.loads(r["payload"])}
                  for r in rows]
        def plan_it():
            for p in replaced:
                self._trash_row(p, "restore", "replaced_by_restore", op_id)
            self._start_op(kind, {"op_id": op_id, "upsert": upsert, "delete": [drop] if drop else [],
                                  "restore": [r["id"] for r in rows]})
            for pid in {self._proposal_of(r["op_id"]) for r in rows} - {None}:
                self.db.execute("UPDATE proposals SET state='undone', decided_at=? WHERE id=?", (self.clock(), pid))
        self.tx(plan_it)
        self._run_op(op_id)
        for r in rows:
            self.event("restore", op=op_id, memory=r["memory_id"], source=r["source"],
                       proposal=self._proposal_of(r["op_id"]), proposal_type=self._proposal_type(r["op_id"]))
        return op_id

    def _proposal_of(self, op_id):
        row = self.db.execute("SELECT proposal_id p FROM ops WHERE id=?", (op_id,)).fetchone() if op_id else None
        return row["p"] if row else None

    def _proposal_type(self, op_id):
        pid = self._proposal_of(op_id)
        row = self.db.execute("SELECT type FROM proposals WHERE id=?", (pid,)).fetchone() if pid else None
        return row["type"] if row else None

    def purge(self):
        """Quá 30 ngày: xoá hẳn khỏi thùng rác, chỉ giữ hash để nhận ra ký ức bị học lại."""
        now = self.clock()
        def go():
            rows = self.db.execute("SELECT id,hash FROM trash WHERE state='trashed' AND purge_at<=?", (now,)).fetchall()
            for r in rows:
                self.db.execute("INSERT OR REPLACE INTO tombstones(hash,at) VALUES(?,?)", (r["hash"], now))
                self.db.execute("DELETE FROM trash WHERE id=?", (r["id"],))
            return len(rows)
        n = self.tx(go)
        if n:
            self.event("purge", count=n)
        return n

    # --- tool mem0_delete / mem0_update của trợ lý (infra/mem0/patch-trash.py ghi spool) -----------------

    def ingest_spool(self):
        n = 0
        for f in sorted((self.dir / "spool").glob("*.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                point = {"id": d["memory_id"], "payload": d["payload"], "vector": d["vector"]}
            except (OSError, ValueError, KeyError):
                self.event("spool_bad", file=f.name)
                f.rename(f.with_suffix(".bad"))
                continue
            self.tx(lambda: self._trash_row(point, "assistant", f"assistant_{d.get('action', 'delete')}", None, "trashed"))
            f.unlink()
            self.event("delete", memory=d["memory_id"], source="assistant", action=d.get("action"))
            n += 1
        return n

    def reconcile_assistant(self):
        """Tool thất bại sau khi đã ghi spool: ký ức vẫn y nguyên thì bỏ mục thùng rác đó."""
        cutoff = self.clock() - ASSISTANT_GRACE
        rows = self.db.execute("SELECT id,memory_id,hash FROM trash WHERE source='assistant' AND state='trashed'"
                               " AND checked=0 AND deleted_at<=?", (cutoff,)).fetchall()
        for r in rows:
            live = self.q.get([r["memory_id"]])
            if live and member_of(live[0])["hash"] == r["hash"]:
                self.tx(lambda: self.db.execute("DELETE FROM trash WHERE id=?", (r["id"],)))
            else:
                self.tx(lambda: self.db.execute("UPDATE trash SET checked=1 WHERE id=?", (r["id"],)))

    # --- đề xuất ----------------------------------------------------------------------------------

    def add_proposal(self, kind, members, reason, evidence, keep_id=None, merged_text=None, scan_id=None):
        """Thêm vào hàng chờ; None nếu đã từng đề xuất đúng nội dung này (kể cả đã bị từ chối)."""
        pid = uuid.uuid4().hex
        cur = self.db.execute(
            "INSERT OR IGNORE INTO proposals(id,key,type,state,members,keep_id,merged_text,reason,evidence,fingerprint,"
            "scan_id,created_at) VALUES(?,?,?,'pending',?,?,?,?,?,?,?,?)",
            (pid, proposal_key(kind, members), kind, json.dumps(members, ensure_ascii=False), keep_id, merged_text,
             reason, json.dumps(evidence), fingerprint(kind, members, keep_id, merged_text), scan_id, self.clock()))
        return pid if cur.rowcount else None

    def _pending(self, proposal_id, seen_fingerprint):
        row = self.db.execute("SELECT * FROM proposals WHERE id=? AND state='pending'", (proposal_id,)).fetchone()
        if not row:
            raise Gone(proposal_id)
        if row["fingerprint"] != seen_fingerprint:
            raise Stale(proposal_id)
        return row

    def dismiss(self, proposal_id, seen_fingerprint):
        with self.lock:
            row = self._pending(proposal_id, seen_fingerprint)
            self.tx(lambda: self.db.execute("UPDATE proposals SET state='dismissed', decided_at=? WHERE id=?",
                                            (self.clock(), proposal_id)))
            self.event("decision", proposal=proposal_id, type=row["type"], decision="dismiss")

    def approve(self, proposal_id, seen_fingerprint, keep_id=None):
        """Áp dụng đúng nội dung người dùng đã thấy; ký ức đã đổi thì huỷ đề xuất (Stale)."""
        with self.lock:
            row = self._pending(proposal_id, seen_fingerprint)
            members = json.loads(row["members"])
            live = {str(p["id"]): p for p in self.q.get([m["id"] for m in members])}
            for m in members:
                p = live.get(m["id"])
                if not p or member_of(p)["hash"] != m["hash"] or p["payload"].get("updated_at") != m["updated_at"]:
                    self.tx(lambda: self.db.execute("UPDATE proposals SET state='stale', decided_at=? WHERE id=?",
                                                    (self.clock(), proposal_id)))
                    self.event("decision", proposal=proposal_id, type=row["type"], decision="stale")
                    raise Stale(proposal_id)
            self.ensure_snapshot()
            op = self._apply(row, members, live, keep_id)
            self.tx(lambda: self.db.execute("UPDATE proposals SET state='applied', decided_at=?, op_id=? WHERE id=?",
                                            (self.clock(), op, proposal_id)))
            self.event("decision", proposal=proposal_id, type=row["type"], decision="approve", op=op)
            return op

    def _apply(self, row, members, live, keep_id):
        kind, pid = row["type"], row["id"]
        ids = [m["id"] for m in members]
        if kind == "conflict":
            if keep_id not in ids:
                raise BadRequest("conflict needs keep_id")
            drop = [live[i] for i in ids if i != keep_id]
            return self._remove("resolve", drop, "proposal", kind, pid)
        if kind == "duplicate" and row["merged_text"]:
            merged_id = str(uuid.uuid4())
            point = self._merged_point(merged_id, row["merged_text"], [live[i] for i in ids], row["keep_id"])
            return self._remove("merge", [live[i] for i in ids], "proposal", kind, pid, [point], merged_id)
        if kind == "duplicate":
            drop = [live[i] for i in ids if i != row["keep_id"]]
            return self._remove("resolve", drop, "proposal", kind, pid)
        return self._remove("resolve", [live[i] for i in ids], "proposal", kind, pid)

    def _merged_point(self, merged_id, text, sources, keep_id):
        base = next(p for p in sources if str(p["id"]) == keep_id)
        created = min((p["payload"].get("created_at") or "" for p in sources), default="") or now_iso(self.clock())
        payload = dict(base["payload"], data=text, hash=md5(text), text_lemmatized=text, created_at=created,
                       updated_at=now_iso(self.clock()), pa_merged_from=[str(p["id"]) for p in sources])
        return {"id": merged_id, "vector": self.embed(text), "payload": payload}


def _same_vector(a, b, eps=1e-5):
    return len(a) == len(b) and all(abs(x - y) <= eps for x, y in zip(a, b))
