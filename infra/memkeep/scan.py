"""Job dọn ký ức: chỉ đọc qdrant và ghi đề xuất vào hàng chờ, không bao giờ đổi ký ức.

Các bước: code lọc ứng viên (cặp gần nhau bằng vector, từng ký ức chưa xét) → LLM qua lane /bg xét từng
nhóm nhỏ, trả JSON → code kiểm tra lại → ghi hàng chờ. Danh sách việc và con trỏ nằm trong SQLite, mỗi
nhóm xong là commit, nên tắt máy giữa chừng thì lần sau chạy tiếp. Khoá đề xuất là UNIQUE: chạy lại một
nhóm không tạo đề xuất trùng.
"""
import datetime as dt
import json
import math
import re
import time
import urllib.error
import urllib.request
import uuid

from keeper import DAY, fold, member_of, proposal_key

PAIR_MIN = 0.62          # cosine tối thiểu để một cặp được đưa cho LLM xét
NEIGHBOURS = 3           # mỗi ký ức xét tối đa ngần này hàng xóm gần nhất
SINGLE_BATCH = 4         # số ký ức trong một lượt hỏi "có phải sự thật về người dùng không"
MAX_ITEMS = 60           # số nhóm mỗi lần quét; phần còn lại để lần sau
RELEARN_COS = 0.93       # gần thế này với ký ức đã xoá thì coi là học lại
SCAN_EVERY = DAY
CHAT_QUIET = 90          # giây không có chat mới được gọi LLM
MAX_REASON = 240

PAIR_SCHEMA = {"type": "object", "properties": {
    "verdict": {"type": "string", "enum": ["duplicate", "conflict", "keep_both", "unsure"]},
    "keep": {"type": "string", "enum": ["A", "B", ""]},
    "merged": {"type": "string"},
    "reason": {"type": "string"},
    "evidence": {"type": "array", "items": {"type": "string", "enum": ["A", "B"]}},
}, "required": ["verdict", "keep", "merged", "reason", "evidence"]}

SINGLE_SCHEMA = {"type": "object", "properties": {"items": {"type": "array", "items": {
    "type": "object", "properties": {
        "ref": {"type": "string"},
        "verdict": {"type": "string", "enum": ["user_fact", "not_user_fact", "unsure"]},
        "reason": {"type": "string"},
    }, "required": ["ref", "verdict", "reason"]}}}, "required": ["items"]}

PAIR_SYSTEM = """You review two long-term memories about one user of a personal assistant. Be conservative: a wrong \
suggestion is worse than a missed one. If you are not certain, answer keep_both or unsure.

- duplicate: both say the same fact about the user, so removing one loses nothing.
- conflict: both give a different value for one attribute that can only have one value at a time (where the user lives \
now, current employer). Never pick the correct one.
- keep_both: different facts, even when they look alike: different people, pets, dates, trips, items, or things that \
can both be true (likes A and likes B, owned X then also owns Y, a past event and a current state).
- unsure: not enough information.

For duplicate: keep = the clearer memory (A or B). merged = one sentence combining both using only words already in \
them, or "" if keeping one is enough. For other verdicts keep and merged are "".
reason: short, in Vietnamese. evidence: the memories your reason relies on. Reply with JSON only."""

SINGLE_SYSTEM = """You review long-term memories of a personal assistant. A memory must be a fact about the USER: what \
they say about themselves and the people, pets, places and things in their own life, their preferences, habits, plans, \
decisions, and how they want to be helped.

not_user_fact = something the assistant looked up or explained: product specifications, prices, exchange rates, news, \
weather, schedules, scores, search results, definitions, how-to steps, recipes, recommendations, general knowledge, or \
wordings like "User was provided with", "User was told", "User asked about".
user_fact = anything about the user's own life, even when it mentions a product ("User is saving to buy a phone").
unsure = cannot tell. Be conservative: use not_user_fact only when clearly so.

For every memory give ref, verdict and a short reason in Vietnamese. Reply with JSON only."""


def _tokens(text):
    return set(re.findall(r"\w+", fold(text)))


def _numbers(text):
    return set(re.findall(r"\d+(?:[.,:/-]\d+)*", text))


_COMMON = {"user", "người", "nguoi", "họ", "tên"}


def _names(text):
    """Tên riêng: từ viết hoa không đứng đầu câu."""
    out = set()
    for sentence in re.split(r"[.!?\n]+", text):
        words = re.findall(r"\w+", sentence)
        out |= {fold(w) for w in words[1:] if w[:1].isupper() and fold(w) not in _COMMON}
    return out


def _covers(a, b):
    """a có đủ mọi con số và tên riêng của b."""
    return _numbers(b) <= _numbers(a) and _names(b) <= _names(a)


def _reason(out):
    r = out.get("reason")
    return r.strip()[:MAX_REASON] if isinstance(r, str) and r.strip() else None


def check_pair(out, a, b):
    """Kết quả LLM đã qua kiểm tra của code, hoặc None nếu không đủ căn cứ để đề xuất."""
    if not isinstance(out, dict):
        return None
    verdict, reason = out.get("verdict"), _reason(out)
    evidence = out.get("evidence")
    if verdict not in ("duplicate", "conflict") or not reason:
        return None
    if not isinstance(evidence, list) or set(evidence) != {"A", "B"}:
        return None
    if a["text"].strip() == b["text"].strip() and verdict == "conflict":
        return None
    ids = [a["id"], b["id"]]
    if verdict == "conflict":
        return {"type": "conflict", "reason": reason, "evidence": ids, "keep_id": None, "merged_text": None}
    a_full, b_full = _covers(a["text"], b["text"]), _covers(b["text"], a["text"])
    if not a_full and not b_full:      # mỗi bên có một số liệu hay tên riêng bên kia không có: không phải trùng
        return None
    keep = a if out.get("keep") == "A" else b if out.get("keep") == "B" else None
    if keep is None or (keep is a and not a_full) or (keep is b and not b_full):
        keep = a if a_full else b
    merged = out.get("merged") if isinstance(out.get("merged"), str) else ""
    merged = merged.strip()
    known = _tokens(a["text"]) | _tokens(b["text"])
    valid = merged and _tokens(merged) <= known and _covers(merged, a["text"]) and _covers(merged, b["text"])
    return {"type": "duplicate", "reason": reason, "evidence": ids, "keep_id": keep["id"],
            "merged_text": merged if valid and merged != keep["text"].strip() else None}


def check_single(item, by_ref):
    if not isinstance(item, dict) or item.get("verdict") != "not_user_fact":
        return None
    m, reason = by_ref.get(item.get("ref")), _reason(item)
    if not m or not reason:
        return None
    return {"type": "not_user_fact", "reason": reason, "evidence": [m["id"]], "member": m}


def _when(value):
    try:
        t = dt.datetime.fromisoformat(value)
        return t.timestamp() if t.tzinfo else t.replace(tzinfo=dt.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _cos(a, b):
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


class Llm:
    """Lane /bg của llm-proxy: tắt suy nghĩ, chờ chat rảnh, mỗi lần một request."""

    def __init__(self, base):
        self.base = base.rstrip("/")

    def ready(self, quiet=CHAT_QUIET):
        """Chỉ True khi proxy xác nhận chat rảnh. /bg tự hết giờ chờ sau 300 s, nên phải hỏi trước."""
        try:
            with urllib.request.urlopen(f"{self.base}/_idle", timeout=5) as r:
                d = json.load(r)
            return d.get("inflight") == 0 and d.get("quiet", 0) >= quiet
        except (OSError, ValueError, AttributeError):
            return False

    def __call__(self, system, user, schema, max_tokens=400):
        body = {"model": "local-model", "temperature": 0, "max_tokens": max_tokens,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "response_format": {"type": "json_object", "schema": schema}}
        req = urllib.request.Request(f"{self.base}/bg/v1/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=900) as r:
            d = json.load(r)
        return json.loads(d["choices"][0]["message"].get("content") or ""), d.get("usage") or {}


class Scanner:
    def __init__(self, keeper, llm, clock=time.time):
        self.k, self.llm, self.clock = keeper, llm, clock

    def request(self):
        self.k.tx(lambda: self.k.set_meta("scan_requested", "1"))

    def _active(self):
        return self.k.db.execute("SELECT * FROM scans WHERE status='running' ORDER BY started_at DESC LIMIT 1").fetchone()

    def due(self):
        if self.k.meta("scan_requested"):
            return True
        last = self.k.db.execute("SELECT MAX(finished_at) m FROM scans WHERE status='done'").fetchone()["m"]
        return last is None or self.clock() - last >= SCAN_EVERY

    def _reviewed(self, key):
        return self.k.db.execute("SELECT 1 FROM reviewed WHERE key=?", (key,)).fetchone() is not None

    def build_work(self):
        points = self.k.q.scroll(with_vector=True)
        members = {str(p["id"]): member_of(p) for p in points}
        pairs = {}
        for p in points:
            pid = str(p["id"])
            hits = [h for h in self.k.q.search(p["vector"], NEIGHBOURS + 1, PAIR_MIN) if str(h["id"]) != pid]
            for h in hits[:NEIGHBOURS]:
                other = str(h["id"])
                if other in members:
                    pairs[tuple(sorted((pid, other)))] = h["score"]
        work = []
        for ids, _ in sorted(pairs.items(), key=lambda kv: -kv[1]):
            if not self._reviewed(proposal_key("pair", [members[i] for i in ids])):
                work.append({"kind": "pair", "ids": list(ids)})
        singles = [i for i, m in members.items() if not self._reviewed(proposal_key("single", [m]))]
        for n in range(0, len(singles), SINGLE_BATCH):
            work.append({"kind": "single", "ids": singles[n:n + SINGLE_BATCH]})
        return work[:MAX_ITEMS], points

    def relearned(self, points, scan_id):
        """Ký ức tạo SAU khi một ký ức giống hệt đã bị xoá: đưa vào hàng chờ, không tự xoá."""
        rows = self.k.db.execute("SELECT memory_id,hash,vector,deleted_at FROM trash WHERE state='trashed'"
                                 " AND source IN ('user','proposal')").fetchall()
        gone = {r["hash"]: r["at"] for r in self.k.db.execute("SELECT hash,at FROM tombstones").fetchall()}
        n = 0
        for p in points:
            m = member_of(p)
            born = _when(m["created_at"])
            hit = gone.get(m["hash"], float("inf")) < born
            for r in rows:
                if hit:
                    break
                if r["memory_id"] != m["id"] and r["deleted_at"] < born and (
                        r["hash"] == m["hash"] or _cos(json.loads(r["vector"]), p["vector"]) >= RELEARN_COS):
                    hit = True
            if hit and self.k.add_proposal("relearned", [m], "Mem0 đã học lại ký ức bạn từng xoá.", [m["id"]],
                                           scan_id=scan_id):
                n += 1
        return n

    def _begin(self):
        work, points = self.build_work()
        sid = uuid.uuid4().hex
        stats = {"memories": len(points), "items": len(work), "llm_calls": 0, "prompt_tokens": 0,
                 "completion_tokens": 0, "llm_ms": 0, "errors": 0, "proposals": {}}
        def go():
            stats["proposals"]["relearned"] = self.relearned(points, sid)
            self.k.db.execute("INSERT INTO scans(id,status,started_at,work,stats) VALUES(?,'running',?,?,?)",
                              (sid, self.clock(), json.dumps(work), json.dumps(stats)))
            self.k.db.execute("DELETE FROM meta WHERE k='scan_requested'")
        self.k.tx(go)
        return self._active()

    def tick(self, stop=lambda: False):
        """Chạy tới khi xong hoặc phải nhường chat. Trả "done", "paused" hoặc None (chưa tới lúc)."""
        scan = self._active()
        if scan is None:
            if not self.due() or not self.llm.ready():
                return None
            scan = self._begin()
        work = json.loads(scan["work"])
        stats = json.loads(scan["stats"])
        cursor = scan["cursor"]
        while cursor < len(work):
            if stop() or not self.llm.ready():
                return "paused"
            try:
                found, reviews = self._step(work[cursor], stats)
            except OSError:   # LLM / qdrant chưa sẵn sàng: giữ nguyên con trỏ, lần sau làm lại nhóm này
                return "paused"
            except (ValueError, KeyError, TypeError, IndexError):  # JSON hỏng: bỏ qua, không đoán
                stats["errors"] += 1
                found, reviews = [], []
            cursor += 1
            self._commit(scan["id"], cursor, stats, found, reviews)
        self._finish(scan["id"], stats)
        return "done"

    def _step(self, item, stats):
        live = {str(p["id"]): member_of(p) for p in self.k.q.get(item["ids"])}
        members = [live[i] for i in item["ids"] if i in live]
        if item["kind"] == "pair":
            return self._pair(members, stats) if len(members) == 2 else ([], [])
        return self._singles(members, stats) if members else ([], [])

    def _ask(self, system, user, schema, stats):
        t0 = time.monotonic()
        out, usage = self.llm(system, user, schema)
        stats["llm_calls"] += 1
        ms = int((time.monotonic() - t0) * 1000)
        stats["llm_ms"] += ms
        stats["llm_ms_max"] = max(stats.get("llm_ms_max", 0), ms)  # chat mới tới phải chờ tối đa ngần này
        stats["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
        stats["completion_tokens"] += int(usage.get("completion_tokens") or 0)
        return out

    def _pair(self, members, stats):
        a, b = members
        day = lambda m: (m.get("created_at") or "")[:10]
        user = f"A (lưu {day(a)}): {a['text']}\nB (lưu {day(b)}): {b['text']}"
        checked = check_pair(self._ask(PAIR_SYSTEM, user, PAIR_SCHEMA, stats), a, b)
        found = []
        if checked:
            found.append(dict(checked, members=members))
        return found, [(proposal_key("pair", members), checked["type"] if checked else "none")]

    def _singles(self, members, stats):
        refs = {f"M{n + 1}": m for n, m in enumerate(members)}
        user = "\n".join(f"{ref}: {m['text']}" for ref, m in refs.items())
        out = self._ask(SINGLE_SYSTEM, user, SINGLE_SCHEMA, stats)
        found, reviews, flagged = [], [], set()
        for item in out.get("items") or []:
            c = check_single(item, refs)
            if c and c["member"]["id"] not in flagged:
                flagged.add(c["member"]["id"])
                found.append({"type": "not_user_fact", "reason": c["reason"], "evidence": c["evidence"],
                              "keep_id": None, "merged_text": None, "members": [c["member"]]})
        for m in members:
            reviews.append((proposal_key("single", [m]), "not_user_fact" if m["id"] in flagged else "none"))
        return found, reviews

    def _commit(self, scan_id, cursor, stats, found, reviews):
        def go():
            for f in found:
                if self.k.add_proposal(f["type"], f["members"], f["reason"], f["evidence"], f["keep_id"],
                                       f["merged_text"], scan_id):
                    stats["proposals"][f["type"]] = stats["proposals"].get(f["type"], 0) + 1
            for key, verdict in reviews:
                self.k.db.execute("INSERT OR REPLACE INTO reviewed(key,verdict,at) VALUES(?,?,?)",
                                  (key, verdict, self.clock()))
            self.k.db.execute("UPDATE scans SET cursor=?, stats=? WHERE id=?", (cursor, json.dumps(stats), scan_id))
        self.k.tx(go)

    def _finish(self, scan_id, stats):
        now = self.clock()
        row = self.k.db.execute("SELECT started_at FROM scans WHERE id=?", (scan_id,)).fetchone()
        self.k.tx(lambda: self.k.db.execute("UPDATE scans SET status='done', finished_at=?, work='[]', stats=? WHERE id=?",
                                            (now, json.dumps(stats), scan_id)))
        self.k.event("scan", scan=scan_id, seconds=round(now - row["started_at"], 1), **stats)
