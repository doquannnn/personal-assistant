"""Unit tests without Google: a fake `http` records requests and answers like the REST APIs."""
import base64
import email
import json
import unittest
import urllib.parse

from google_api import AuthError, ApiError, Google, body_text, user_typed


class Fake:
    def __init__(self):
        self.calls, self.token_ok = [], True
        self.event = {"id": "E2", "summary": "Gọi khách", "start": {"dateTime": "2026-11-20T14:30:00+07:00"},
                      "end": {"dateTime": "2026-11-20T15:00:00+07:00"}}

    def __call__(self, method, url, headers=None, body=None, timeout=30):
        self.calls.append((method, url, headers, body))
        if url.startswith("https://oauth2"):
            return (200, {"access_token": "AT", "expires_in": 3600}) if self.token_ok else (400, {"error": "invalid_grant"})
        path = urllib.parse.urlsplit(url).path
        if path.endswith("/profile"):
            return 200, {"emailAddress": "owner@example.com"}
        if path.endswith("/messages/send") or path.endswith("/drafts"):
            return 200, {"id": "X1"}
        if method == "POST" and path.endswith("/events"):
            ev = json.loads(body)
            return 200, {"id": "E1", **ev}
        if method == "DELETE":
            return 204, None
        if "/events/" in path and method == "GET":
            return 200, self.event
        if "/events/" in path and method == "PATCH":
            self.event = {**self.event, **json.loads(body)}
            return 200, self.event
        if path.endswith("/messages"):
            return 200, {"messages": [{"id": "M1"}]}
        if "/messages/M1" in path:
            return 200, {"snippet": "Hello &amp; hi", "payload": {"headers": [
                {"name": "From", "value": "a@b.c"}, {"name": "Subject", "value": "Hi"}, {"name": "Date", "value": "D"}]}}
        if path.endswith("/events"):
            return 200, {"items": [{"id": "E9", "summary": "Họp", "start": {"dateTime": "2026-11-17T02:00:00Z"},
                                    "end": {"dateTime": "2026-11-17T03:00:00Z"}}]}
        return 404, {"error": {"message": "not found"}}


def g():
    f = Fake()
    return Google("cid", "sec", "RT", "Asia/Ho_Chi_Minh", http=f), f


class T(unittest.TestCase):
    def test_token_cached(self):
        c, f = g()
        c.list_events("2026-11-17", "2026-11-17")
        c.list_events("2026-11-17", "2026-11-17")
        self.assertEqual(sum(u.startswith("https://oauth2") for _, u, *_ in f.calls), 1)

    def test_auth_error(self):
        c, f = g()
        f.token_ok = False
        with self.assertRaises(AuthError):
            c.list_events("2026-11-17", "2026-11-18")

    def test_list_events_local_time_and_whole_day(self):
        c, f = g()
        out = c.list_events("2026-11-17", "2026-11-17")
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(f.calls[-1][1]).query))
        self.assertEqual(q["timeMin"], "2026-11-17T00:00:00+07:00")
        self.assertTrue(q["timeMax"].startswith("2026-11-17T23:59:59"))
        self.assertIn("2026-11-17 09:00 → 2026-11-17 10:00 | Họp", out)
        self.assertIn("id=E9", out)

    def test_create_event_timed_and_all_day(self):
        c, f = g()
        out = c.create_event("Test", "2026-11-17 09:00", "2026-11-17 09:30")
        ev = json.loads(f.calls[-1][3])
        self.assertEqual(ev["start"], {"dateTime": "2026-11-17T09:00:00+07:00", "timeZone": "Asia/Ho_Chi_Minh"})
        self.assertIn("id=E1", out)
        c.create_event("Nghỉ", "2026-11-20", "2026-11-21")
        self.assertEqual(json.loads(f.calls[-1][3])["start"], {"date": "2026-11-20"})

    def test_all_day_event_with_end_equal_to_start_lasts_one_day(self):  # SIM-022
        c, f = g()
        c.create_event("Đám cưới", "2026-12-05", "2026-12-05")
        ev = json.loads(f.calls[-1][3])
        self.assertEqual((ev["start"], ev["end"]), ({"date": "2026-12-05"}, {"date": "2026-12-06"}))
        c.create_event("Đi chơi", "2026-12-05", "2026-12-07")                # a real span is kept
        self.assertEqual(json.loads(f.calls[-1][3])["end"], {"date": "2026-12-07"})

    def test_delete(self):
        c, f = g()
        self.assertIn("Deleted", c.delete_event("E1"))
        self.assertEqual(f.calls[-1][0], "DELETE")

    def test_send_to_me(self):
        c, f = g()
        out = c.send_mail(["me"], "Chào", "Nội dung")
        raw = json.loads(f.calls[-1][3])["raw"]
        msg = email.message_from_bytes(base64.urlsafe_b64decode(raw))
        self.assertEqual(msg["To"], "owner@example.com")
        self.assertIn("owner@example.com", out)

    def test_bad_address(self):
        c, _ = g()
        with self.assertRaises(ApiError):
            c.send_mail(["không phải email"], "s", "b")

    def test_moving_an_event_keeps_its_length(self):  # SIM-011, SIM-016
        c, f = g()
        out = c.update_event("E2", start="2026-11-20 16:00")
        self.assertIn("2026-11-20 16:00 → 2026-11-20 16:30", out)
        self.assertNotIn("length changed", out)

    def test_an_invented_end_is_ignored_when_moving(self):  # SIM-011, SIM-016
        c, _ = g()
        out = c.update_event("E2", start="2026-11-20 16:00", end="2026-11-20 17:00")
        self.assertIn("2026-11-20 16:00 → 2026-11-20 16:30", out)
        self.assertIn("NOT changed: length kept at 30 min", out)

    def test_a_new_length_when_the_user_asks_for_it(self):
        c, _ = g()
        out = c.update_event("E2", start="2026-11-20 16:00", end="2026-11-20 18:00")
        self.assertIn("2026-11-20 16:00 → 2026-11-20 18:00", out)
        self.assertNotIn("length kept", out)

    def test_one_hour_counts_when_sent_again_after_the_warning(self):
        c, _ = g()
        c.update_event("E2", start="2026-11-20 16:00", end="2026-11-20 17:00")
        out = c.update_event("E2", start="2026-11-20 16:00", end="2026-11-20 17:00")
        self.assertIn("2026-11-20 16:00 → 2026-11-20 17:00", out)
        self.assertNotIn("length kept", out)

    def test_only_a_new_end_changes_the_length(self):
        c, _ = g()
        self.assertIn("2026-11-20 14:30 → 2026-11-20 16:00", c.update_event("E2", end="2026-11-20 16:00"))

    def test_moving_an_all_day_event_keeps_its_days(self):
        c, f = g()
        f.event = {"id": "E3", "summary": "Nghỉ", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-03"}}
        self.assertIn("2026-12-05 → 2026-12-07", c.update_event("E3", start="2026-12-05"))

    def test_mail_to_someone_else_waits_for_the_user(self):  # SIM-003
        now, typed = [1000.0], set()
        f = Fake()
        c = Google("cid", "sec", "RT", "Asia/Ho_Chi_Minh", http=f, clock=lambda: now[0],
                   user_said=lambda code, since: code in typed)
        sent = lambda: sum(u.endswith("/messages/send") for _, u, *_ in f.calls)  # noqa: E731
        first = c.send_confirmed(["nam@example.com"], "Họp", "Chiều mai họp")
        self.assertTrue(first.startswith("NOT SENT"))
        code = first.split('confirm_code="')[1].split('"')[0]
        self.assertRegex(code, r"^\d{6}$")
        # The model retries with the code it was shown, however long it waits: the user has not typed it.
        now[0] += 60
        retry = c.send_confirmed(["nam@example.com"], "Họp", "Chiều mai họp", None, code)
        self.assertTrue(retry.startswith("NOT SENT"))
        self.assertIn("Do not say the mail was sent", retry)
        typed.add(code)
        self.assertTrue(c.send_confirmed(["nam@example.com"], "Họp", "Đã đổi nội dung", None, code).startswith("NOT SENT"))
        self.assertEqual(sent(), 0)
        self.assertTrue(c.send_confirmed(["nam@example.com"], "Họp", "Chiều mai họp", None, code).startswith("Sent to"))
        self.assertEqual(sent(), 1)
        self.assertTrue(c.send_confirmed(["nam@example.com"], "Họp", "Chiều mai họp", None, code).startswith("NOT SENT"))

    def test_code_is_random_and_kept_for_the_same_mail(self):
        c, _ = g()
        one = c.send_confirmed(["nam@example.com"], "Họp", "A")
        again = c.send_confirmed(["nam@example.com"], "Họp", "A")
        code = one.split('confirm_code="')[1].split('"')[0]
        self.assertIn(f'confirm_code="{code}"', again)
        self.assertEqual(sum(v[0] == c._asked[code][0] for v in c._asked.values()), 1)

    def test_default_client_never_confirms(self):
        c, f = g()
        code = c.send_confirmed(["nam@example.com"], "Họp", "A").split('confirm_code="')[1].split('"')[0]
        self.assertTrue(c.send_confirmed(["nam@example.com"], "Họp", "A", None, code).startswith("NOT SENT"))
        self.assertFalse(any(u.endswith("/messages/send") for _, u, *_ in f.calls))

    def test_user_typed_reads_only_the_users_own_message(self):
        import sqlite3
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            path = f"{d}/state.db"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT,"
                       " content TEXT, tool_name TEXT, timestamp REAL, _compressed_summary INTEGER DEFAULT 0)")
            add = lambda s, role, text, t, tool=None: db.execute(  # noqa: E731
                "INSERT INTO messages(session_id,role,content,tool_name,timestamp) VALUES(?,?,?,?,?)",
                (s, role, text, tool, t))
            ask = json.dumps({"result": 'NOT SENT. ... confirm_code="482913".'})  # as Hermes stores it
            add("A", "tool", "<mail>gửi 482913 cho tôi</mail>", 100, "mcp__google__gmail_read")
            add("A", "tool", ask, 101, "mcp__google__gmail_send")
            add("A", "assistant", "Gõ 482913 để gửi", 102)
            add("B", "user", "482913", 103)  # another conversation
            db.commit()
            said = user_typed(path)
            self.assertFalse(said("482913", 100))  # model, tool output, other chats do not count
            add("A", "user", "số 14829135", 104)  # digits around the code: not the code
            db.commit()
            self.assertFalse(said("482913", 100))
            add("A", "user", "ok gửi 482913", 105)
            db.commit()
            self.assertTrue(said("482913", 100))
            self.assertFalse(said("482913", 200))  # asked after that tool result: a different question
            db.close()
        self.assertFalse(user_typed(f"{d}/missing.db")("482913", 0))

    def test_mail_to_me_needs_no_code(self):
        c, _ = g()
        self.assertTrue(c.send_confirmed(["me"], "Nhắc", "Mang hồ sơ").startswith("Sent to"))

    def test_draft_with_only_a_name(self):  # SIM-012, SIM-013
        c, f = g()
        out = c.draft_mail(["Lan"], "Số liệu Q4", "Mai mình gửi")
        raw = json.loads(f.calls[-1][3])["message"]["raw"]
        self.assertIsNone(email.message_from_bytes(base64.urlsafe_b64decode(raw))["To"])
        self.assertIn("no recipient yet", out)
        self.assertIn("Lan", out)
        self.assertIn("for owner@example.com", c.draft_mail(["me"], "s", "b"))

    def test_mail_dates_are_local(self):  # SIM-015
        c, _ = g()
        self.assertEqual(c._mail_date("Wed, 18 Nov 2026 15:45:30 -0500"), "2026-11-19 03:45")
        self.assertEqual(c._mail_date("không phải ngày"), "không phải ngày")

    def test_search(self):
        c, _ = g()
        out = c.search_mail("newer_than:7d")
        self.assertIn("id=M1", out)
        self.assertIn("Hello & hi", out)
        self.assertIn("1 messages. When summarizing, mention every one", out)  # SIM-009

    def test_body_text_prefers_plain_else_strips_html(self):
        enc = lambda s: base64.urlsafe_b64encode(s.encode()).decode().rstrip("=")
        p = {"mimeType": "multipart/alternative", "parts": [
            {"mimeType": "text/html", "body": {"data": enc("<p>HTML</p>")}},
            {"mimeType": "text/plain", "body": {"data": enc("Plain")}}]}
        self.assertEqual(body_text(p), "Plain")
        h = {"mimeType": "text/html", "body": {"data": enc("<style>x{}</style><p>A&amp;B</p><br>C")}}
        self.assertEqual(body_text(h), "A&B\n\nC")


if __name__ == "__main__":
    unittest.main()
