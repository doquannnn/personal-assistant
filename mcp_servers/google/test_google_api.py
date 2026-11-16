"""Unit tests without Google: a fake `http` records requests and answers like the REST APIs."""
import base64
import email
import json
import unittest
import urllib.parse

from google_api import AuthError, ApiError, Google, body_text


class Fake:
    def __init__(self):
        self.calls, self.token_ok = [], True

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

    def test_search(self):
        c, _ = g()
        out = c.search_mail("newer_than:7d")
        self.assertIn("id=M1", out)
        self.assertIn("Hello & hi", out)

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
