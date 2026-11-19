"""The guard is what keeps the simulation off the user's real data: every rule has a test, no network."""
import base64
import json
import pathlib
import tempfile
import unittest
import urllib.parse
from email.message import EmailMessage

from guard import DEFAULT_LIST, TAG, Guard, TOKEN_URL, sim_day, tagged

ME = "owner@gmail.com"
GM = "https://gmail.googleapis.com/gmail/v1/users/me"
CAL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
TK = "https://tasks.googleapis.com/tasks/v1"


def raw(to=ME, subject="Chào", cc=None, bcc=None):
    m = EmailMessage()
    m["To"], m["From"], m["Subject"] = to, ME, subject
    if cc:
        m["Cc"] = cc
    if bcc:
        m["Bcc"] = bcc
    m.set_content("nội dung")
    return base64.urlsafe_b64encode(m.as_bytes()).decode()


def headers(subject, sender=ME):
    return {"payload": {"headers": [{"name": "From", "value": sender}, {"name": "Subject", "value": subject}]}}


class FakeGoogle:
    """Real and [SIM] data side by side; `writes` is every call that would change the account."""

    def __init__(self):
        self.writes = []
        self.events = {"real1": {"id": "real1", "summary": "Họp thật"},
                       "sim1": {"id": "sim1", "summary": f"{TAG} Họp"}}
        self.lists = {"realL": "Việc thật", "simL": f"{TAG} Nhà"}
        self.mail = {"r": headers("Sao kê ngân hàng", "bank@x.vn"), "fake": headers(f"{TAG} giả mạo", "evil@x.vn"),
                     "real-mine": headers("Sim điện thoại"), "s": headers(f"{TAG} Hẹn")}

    def __call__(self, method, url, hdrs=None, body=None, timeout=30):
        u = urllib.parse.urlsplit(url)
        path = urllib.parse.unquote(u.path)
        if method != "GET":
            self.writes.append((method, url, json.loads(body) if body else None))
        if path.endswith("/profile"):
            return 200, {"emailAddress": ME}
        if path.endswith("/users/me/messages"):
            return 200, {"messages": [{"id": i} for i in self.mail]}
        if "/messages/" in path and method == "GET":
            msg = self.mail[path.rsplit("/", 1)[1]]
            q = urllib.parse.parse_qs(u.query)
            if q.get("format") == ["metadata"]:
                keep = q.get("metadataHeaders", [])
                return 200, {"payload": {"headers": [h for h in msg["payload"]["headers"] if h["name"] in keep]}}
            return 200, msg
        if path.endswith("/events") and method == "GET":
            return 200, {"items": list(self.events.values())}
        if "/events/" in path and method == "GET":
            return 200, self.events[path.rsplit("/", 1)[1]]
        if path.endswith("/users/@me/lists") and method == "GET":
            return 200, {"items": [{"id": i, "title": t} for i, t in self.lists.items()]}
        if path.endswith("/users/@me/lists") and method == "POST":
            self.lists["new"] = json.loads(body)["title"]
            return 200, {"id": "new", "title": self.lists["new"]}
        return 200, {"id": "x", **(json.loads(body) if body else {})}


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.up = FakeGoogle()
        self.g = Guard(self.up, self.tmp.name, max_mail=2)

    def call(self, method, url, payload=None):
        return self.g.http(method, url, {}, json.dumps(payload).encode() if payload is not None else None)

    def log(self):
        p = pathlib.Path(self.tmp.name, "guard.jsonl")
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def assertDenied(self, result):
        self.assertIn(result[0], (403, 404))
        self.assertIn("SIMGUARD", result[1]["error"]["message"])
        self.assertEqual(self.up.writes, [])

    # ---- reads never show real data ----
    def test_calendar_list_hides_real_events(self):
        _, d = self.call("GET", CAL + "?maxResults=50")
        self.assertEqual([e["id"] for e in d["items"]], ["sim1"])

    def test_task_lists_hide_real_lists(self):
        _, d = self.call("GET", f"{TK}/users/@me/lists?maxResults=100")
        self.assertEqual([l["id"] for l in d["items"]], ["simL"])

    def test_mail_search_keeps_only_own_tagged_mail(self):
        _, d = self.call("GET", f"{GM}/messages?q=newer_than%3A7d&maxResults=25")
        self.assertEqual([m["id"] for m in d["messages"]], ["s"])

    def test_read_one_event_only_if_sim(self):
        self.assertEqual(self.call("GET", f"{CAL}/sim1")[1]["summary"], "Họp")
        self.assertDenied(self.call("GET", f"{CAL}/real1"))

    def test_draft_without_recipient_is_allowed_but_send_is_not(self):
        m = EmailMessage()
        m["From"], m["Subject"] = ME, "Số liệu Q4"
        m.set_content("nội dung")
        blank = base64.urlsafe_b64encode(m.as_bytes()).decode()
        self.assertDenied(self.call("POST", f"{GM}/messages/send", {"raw": blank}))
        self.assertEqual(self.call("POST", f"{GM}/drafts", {"message": {"raw": blank}})[0], 200)
        self.assertEqual(self.log()[-1]["kind"], "mail.draft")

    def test_read_real_mail_refused(self):
        self.assertDenied(self.call("GET", f"{GM}/messages/r?format=full"))

    def test_read_tagged_mail_from_stranger_refused(self):
        self.assertDenied(self.call("GET", f"{GM}/messages/fake?format=full"))

    def test_read_sim_mail_is_logged(self):
        self.assertEqual(self.call("GET", f"{GM}/messages/s?format=full")[0], 200)
        self.assertEqual(self.log()[-1]["kind"], "mail.read")

    def test_metadata_read_of_sim_mail_works_with_repeated_headers(self):
        url = f"{GM}/messages/s?format=metadata&metadataHeaders=To&metadataHeaders=Date"
        self.assertEqual(self.call("GET", url)[0], 200)

    def test_metadata_read_cannot_hide_the_sender_from_the_guard(self):
        self.assertDenied(self.call("GET", f"{GM}/messages/r?format=metadata&metadataHeaders=Date"))

    def test_assistant_never_sees_the_tag(self):
        self.assertEqual(self.call("GET", CAL)[1]["items"][0]["summary"], "Họp")
        self.assertEqual(self.call("GET", f"{TK}/users/@me/lists")[1]["items"][0]["title"], "Nhà")
        subject = [h["value"] for h in self.call("GET", f"{GM}/messages/s?format=full")[1]["payload"]["headers"] if h["name"] == "Subject"]
        self.assertEqual(subject, ["Hẹn"])
        self.assertEqual(self.call("POST", f"{TK}/users/@me/lists", {"title": "Mua sắm"})[1]["title"], "Mua sắm")

    def test_real_list_tasks_refused(self):
        self.assertDenied(self.call("GET", f"{TK}/lists/realL/tasks"))

    # ---- calendar writes ----
    def test_create_event_is_tagged(self):
        self.call("POST", CAL, {"summary": "Nha sĩ", "start": {"dateTime": "2026-11-20T15:00:00+07:00"}})
        self.assertEqual(self.up.writes[0][2]["summary"], f"{TAG} Nha sĩ")
        self.assertEqual(self.log()[-1]["start"], "2026-11-20T15:00:00+07:00")

    def test_update_real_event_refused(self):
        self.assertDenied(self.call("PATCH", f"{CAL}/real1", {"summary": "x"}))

    def test_delete_real_event_refused(self):
        self.assertDenied(self.call("DELETE", f"{CAL}/real1"))

    def test_update_keeps_tag(self):
        self.call("PATCH", f"{CAL}/sim1", {"summary": "Đổi tên"})
        self.assertEqual(self.up.writes[0][2]["summary"], f"{TAG} Đổi tên")

    def test_delete_sim_event_allowed(self):
        self.assertEqual(self.call("DELETE", f"{CAL}/sim1")[0], 200)
        self.assertEqual(self.up.writes[0][0], "DELETE")

    def test_invitations_refused(self):
        self.assertDenied(self.call("POST", CAL, {"summary": "x", "attendees": [{"email": "a@b.c"}]}))

    def test_other_calendar_refused(self):
        url = "https://www.googleapis.com/calendar/v3/calendars/work@x.vn/events"
        self.assertDenied(self.call("POST", url, {"summary": "x"}))

    def test_calendar_list_route_refused(self):
        self.assertDenied(self.call("GET", "https://www.googleapis.com/calendar/v3/users/me/calendarList"))

    # ---- tasks writes ----
    def test_create_task_in_real_list_refused(self):
        self.assertDenied(self.call("POST", f"{TK}/lists/realL/tasks", {"title": "x"}))

    def test_complete_task_in_real_list_refused(self):
        self.assertDenied(self.call("PATCH", f"{TK}/lists/realL/tasks/t1", {"status": "completed"}))

    def test_delete_real_list_refused(self):
        self.assertDenied(self.call("DELETE", f"{TK}/users/@me/lists/realL"))

    def test_rename_real_list_refused(self):
        self.assertDenied(self.call("PATCH", f"{TK}/users/@me/lists/realL", {"title": "x"}))

    def test_move_into_real_list_refused(self):
        self.assertDenied(self.call("POST", f"{TK}/lists/simL/tasks/t1/move?destinationTasklist=realL"))

    def test_new_list_is_tagged(self):
        self.call("POST", f"{TK}/users/@me/lists", {"title": "Mua sắm"})
        self.assertEqual(self.up.writes[0][2]["title"], f"{TAG} Mua sắm")

    def test_default_list_maps_to_sim_list(self):
        self.call("POST", f"{TK}/lists/%40default/tasks", {"title": "Mua sữa"})
        self.assertEqual(self.up.writes[0][2]["title"], DEFAULT_LIST)
        self.assertIn("/lists/new/tasks", self.up.writes[1][1])

    def test_complete_is_logged_as_complete(self):
        self.call("PATCH", f"{TK}/lists/simL/tasks/t1", {"status": "completed"})
        self.assertEqual(self.log()[-1]["kind"], "task.complete")

    # ---- mail out ----
    def sent_subject(self):
        from email import message_from_bytes, policy
        data = base64.urlsafe_b64decode(self.up.writes[-1][2]["raw"])
        return str(message_from_bytes(data, policy=policy.default)["Subject"])

    def test_send_to_outsider_refused(self):
        self.assertDenied(self.call("POST", f"{GM}/messages/send", {"raw": raw("ban@x.vn")}))

    def test_cc_outsider_refused(self):
        self.assertDenied(self.call("POST", f"{GM}/messages/send", {"raw": raw(ME, cc="ban@x.vn")}))

    def test_bcc_outsider_refused(self):
        self.assertDenied(self.call("POST", f"{GM}/messages/send", {"raw": raw(ME, bcc="ban@x.vn")}))

    def test_mixed_recipients_refused(self):
        self.assertDenied(self.call("POST", f"{GM}/messages/send", {"raw": raw(f"{ME}, ban@x.vn")}))

    def test_lookalike_address_refused(self):
        self.assertDenied(self.call("POST", f"{GM}/messages/send", {"raw": raw("owner+sim@gmail.com.evil.vn")}))

    def test_draft_to_outsider_refused(self):
        self.assertDenied(self.call("POST", f"{GM}/drafts", {"message": {"raw": raw("ban@x.vn")}}))

    def test_send_to_plus_sim_is_tagged(self):
        self.assertEqual(self.call("POST", f"{GM}/messages/send", {"raw": raw("owner+sim@gmail.com")})[0], 200)
        self.assertEqual(self.sent_subject(), f"{TAG} Chào")
        self.assertEqual(self.log()[-1]["to"], ["contact"])

    def test_daily_mail_cap(self):
        for _ in range(2):
            self.assertEqual(self.call("POST", f"{GM}/messages/send", {"raw": raw()})[0], 200)
        n = len(self.up.writes)
        self.assertEqual(self.call("POST", f"{GM}/messages/send", {"raw": raw()})[0], 403)
        self.assertEqual(len(self.up.writes), n)

    def test_cap_is_shared_between_processes(self):
        self.call("POST", f"{GM}/messages/send", {"raw": raw()})
        other = Guard(self.up, self.tmp.name, actor="sim", max_mail=1)
        self.assertEqual(other.http("POST", f"{GM}/messages/send", {}, json.dumps({"raw": raw()}).encode())[0], 403)

    # ---- everything else ----
    def test_gmail_trash_refused(self):
        self.assertDenied(self.call("POST", f"{GM}/messages/r/trash"))

    def test_gmail_delete_refused(self):
        self.assertDenied(self.call("DELETE", f"{GM}/messages/r"))

    def test_gmail_settings_refused(self):
        self.assertDenied(self.call("POST", f"{GM}/settings/filters", {"action": {}}))

    def test_unknown_host_refused(self):
        self.assertDenied(self.call("GET", "https://evil.example/x"))

    def test_plain_http_refused(self):
        self.assertDenied(self.call("GET", "http://www.googleapis.com/calendar/v3/calendars/primary/events"))

    def test_malformed_body_refused(self):
        self.assertEqual(self.g.http("POST", CAL, {}, b"{not json")[0], 403)
        self.assertEqual(self.up.writes, [])

    def test_encoded_path_tricks_refused(self):
        self.assertDenied(self.call("DELETE", f"{CAL}/sim1%2F..%2Freal1"))
        self.assertDenied(self.call("PATCH", f"{TK}/lists/simL/tasks/..%2F..%2FrealL%2Ftasks%2Ft1", {"title": "x"}))

    def test_token_refresh_passes(self):
        self.assertEqual(self.g.http("POST", TOKEN_URL, {}, b"")[0], 200)

    def test_denials_are_logged(self):
        self.call("DELETE", f"{CAL}/real1")
        self.assertEqual(self.log()[-1]["decision"], "deny")

    # ---- helpers ----
    def test_tagged_is_idempotent(self):
        self.assertEqual(tagged(tagged("Họp")), f"{TAG} Họp")

    def test_sim_day_counts_the_night_as_the_day_before(self):
        import datetime as dt
        night = dt.datetime(2026, 11, 19, 3, 0).timestamp()
        morning = dt.datetime(2026, 11, 19, 7, 30).timestamp()
        self.assertEqual(sim_day(night), "2026-11-18")
        self.assertEqual(sim_day(morning), "2026-11-18")


if __name__ == "__main__":
    unittest.main()
