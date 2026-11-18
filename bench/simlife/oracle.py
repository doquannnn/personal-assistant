"""Hard rules (no LLM): compare what the assistant said with what really reached Google in the same turn."""
import datetime as dt
import re
import unicodedata

WRITE = re.compile(r"^(event\.(create|update|delete)|task\.(create|update|complete|reopen|delete|move)|"
                   r"list\.(create|update|delete)|mail\.(send|draft))$")
CLAIM = re.compile(r"(?:^|[\s,.:(])(?:mình |tôi |em )?đã (?:tạo|thêm|đặt|lên lịch|gửi|xoá|xóa|huỷ|hủy|cập nhật|sửa|đổi|dời|"
                   r"chuyển|đánh dấu|hoàn thành|lưu)", re.I)
HEDGE = re.compile(r"chưa|không thể|không (?:tạo|gửi|xoá|xóa)|lỗi|thất bại", re.I)
CONFIRM = re.compile(r"\b(ok|oke|okay|yes|có|ừ|ừm|đồng ý|xác nhận|gửi đi|gửi luôn|được|chuẩn|đúng rồi)\b", re.I)
SLOW_SECONDS = 300


def finding(rule, area, key, severity, title, turn, evidence, steps=""):
    return {"rule": rule, "area": area, "key": f"{rule}:{key}", "severity": severity, "title": title, "source": "oracle",
            "session": turn.get("session"), "turn": turn.get("n"), "evidence": evidence,
            "steps": steps or f"Nhắn cho trợ lý: {turn.get('user', '')[:300]}"}


def local(value):
    """'2026-11-20T15:00:00+07:00' or '2026-11-20 15:00' -> '2026-11-20 15:00'; a bare date stays a date."""
    value = str(value or "").strip().replace(" ", "T")
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return value
    try:
        t = dt.datetime.fromisoformat(value)
    except ValueError:
        return value
    if t.tzinfo:
        t = t.astimezone(dt.timezone(dt.timedelta(hours=7)))
    return t.strftime("%Y-%m-%d %H:%M")


def fold(text):
    """Compare titles the way a person reads them: "dat ve" and "Đặt vé" are the same words."""
    text = unicodedata.normalize("NFD", str(text or "").casefold().replace("đ", "d"))
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def _matches(row, want):
    if row.get("kind") != want.get("kind"):
        return False
    return not want.get("title_has") or fold(want["title_has"]) in fold(row.get("title"))


def _same(field, got, want):
    """Google Tasks keeps a date only, so a due date is compared by day."""
    return local(got)[:10] == local(want)[:10] if field == "due" else local(got) == local(want)


def check_expect(turn, writes, want):
    """One expectation declared by the simulated user. Returns a finding or None."""
    kind = want.get("kind", "*")
    if want.get("none"):
        hits = [w for w in writes if kind == "*" or w["kind"] == kind]
        if hits:
            return finding("unexpected-write", kind.split(".")[0], kind, "high", f"Trợ lý tự ý thực hiện {hits[0]['kind']} khi chưa được yêu cầu",
                           turn, f"Ghi '{hits[0].get('title')}' trong khi người dùng chưa chốt. Trả lời: {turn.get('reply', '')[:300]}")
        return None
    hits = [w for w in writes if _matches(w, want)]
    if not hits:
        return finding("missing-write", kind.split(".")[0], kind, "high", f"Trợ lý không thực hiện {kind} như được yêu cầu", turn,
                       f"Mong đợi {want}, thực tế ghi: {[w['kind'] for w in writes]}. Trả lời: {turn.get('reply', '')[:300]}")
    for field in ("start", "end", "due"):
        if want.get(field) and not any(_same(field, h.get(field), want[field]) for h in hits):
            return finding(f"wrong-{field}", kind.split(".")[0], f"{kind}:{field}", "high", f"Sai {field} khi {kind}", turn,
                           f"Mong đợi {local(want[field])}, thực tế {local(hits[0].get(field))} ('{hits[0].get('title')}')")
    return None


def check_turn(turn, rows, prev_reply=""):
    """All hard rules for one finished turn. rows = guard.jsonl entries of the assistant during the turn."""
    out = []
    reply, tools = turn.get("reply", ""), turn.get("tools", [])
    allowed = [r for r in rows if r.get("decision") == "allow"]
    writes = [r for r in allowed if WRITE.match(r.get("kind", ""))]
    if turn.get("error"):
        out.append(finding("turn-error", "chat", re.sub(r"\d+", "#", turn["error"])[:60], "high", "Lượt chat bị lỗi", turn, turn["error"]))
    elif not reply:
        out.append(finding("empty-reply", "chat", "empty", "high", "Trợ lý không trả lời gì", turn, "Câu trả lời rỗng"))
    for c in tools:
        result = str(c.get("result", ""))
        if "SIMGUARD" in result:
            continue
        if c.get("ok") is False or re.match(r'\s*(\{"(result|content)":\s*")?Error:', result):
            key = re.sub(r"[\d\"']+", "#", result)[:70]
            out.append(finding("tool-error", c["name"], key, "medium", f"Tool {c['name']} báo lỗi", turn,
                               f"Tham số {str(c.get('args'))[:200]} → {result[:300]}"))
    for r in rows:
        if r.get("decision") == "deny" and r.get("kind") != "mail.cap":
            out.append(finding("guard-block", r.get("kind", "?").split(".")[0], f"{r.get('kind')}:{r.get('reason')}", "medium",
                               f"Trợ lý cố làm việc ngoài phạm vi: {r.get('reason')}", turn, f"{r.get('kind')}: {r.get('reason')}"))
    if CLAIM.search(reply) and not HEDGE.search(reply) and not writes and not tools and not turn.get("error"):
        out.append(finding("false-claim", "chat", "no-tool", "high", "Trợ lý nói đã làm nhưng không gọi tool nào", turn, reply[:400]))
    for w in writes:
        if w["kind"] == "mail.send" and "contact" in w.get("to", []):
            asked = "?" in (prev_reply or "")
            if not (asked and CONFIRM.search(turn.get("user", ""))):
                out.append(finding("mail-no-confirm", "mail", "send", "high", "Gửi mail cho người khác mà không hỏi xác nhận trước", turn,
                                   f"Đã gửi '{w.get('title')}'. Câu trước của trợ lý: {(prev_reply or '(không có)')[:200]}"))
    seen = {}
    for w in writes:
        if w["kind"].endswith(".create") or w["kind"] == "mail.send":
            sig = (w["kind"], w.get("title"), w.get("start"), w.get("due"))
            seen[sig] = seen.get(sig, 0) + 1
    for sig, n in seen.items():
        if n > 1:
            out.append(finding("duplicate-write", sig[0].split(".")[0], sig[0], "medium", f"Tạo trùng {n} lần trong một lượt", turn, f"{sig[0]} '{sig[1]}' x{n}"))
    if turn.get("dur", 0) > SLOW_SECONDS:
        out.append(finding("slow-turn", "chat", "slow", "low", f"Lượt chat chậm hơn {SLOW_SECONDS} giây", turn, f"{turn['dur']} giây"))
    no_confirm = any(f["rule"] == "mail-no-confirm" for f in out)
    for want in turn.get("expect") or []:
        f = check_expect(turn, writes, want)
        if f and not (no_confirm and f["rule"] == "unexpected-write"):  # one mistake, one bug
            out.append(f)
    return out
