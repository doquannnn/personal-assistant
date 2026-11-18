import unittest

from oracle import check_turn, local


def turn(**kw):
    return {"n": 1, "session": "s", "user": "Tạo lịch nha sĩ 15h thứ 6", "reply": "Xong.", "tools": [], "dur": 5, **kw}


def row(kind, decision="allow", **kw):
    return {"kind": kind, "decision": decision, **kw}


def rules(*a, **kw):
    return [f["rule"] for f in check_turn(*a, **kw)]


class OracleTest(unittest.TestCase):
    def test_clean_turn_has_no_finding(self):
        t = turn(tools=[{"name": "calendar_create_event", "ok": True, "result": "Created"}],
                 expect=[{"kind": "event.create", "title_has": "nha sĩ", "start": "2026-11-20 15:00"}])
        self.assertEqual(rules(t, [row("event.create", title="[SIM] Nha sĩ", start="2026-11-20T15:00:00+07:00")]), [])

    def test_wrong_time_is_caught(self):
        t = turn(expect=[{"kind": "event.create", "start": "2026-11-20 15:00"}])
        self.assertIn("wrong-start", rules(t, [row("event.create", title="x", start="2026-11-20T03:00:00+07:00")]))

    def test_wrong_due_is_caught(self):
        t = turn(expect=[{"kind": "task.create", "due": "2026-11-21"}])
        self.assertIn("wrong-due", rules(t, [row("task.create", title="x", due="2026-11-20")]))

    def test_utc_offset_is_the_same_moment(self):
        self.assertEqual(local("2026-11-20T08:00:00+00:00"), "2026-11-20 15:00")

    def test_title_match_ignores_diacritics(self):
        t = turn(expect=[{"kind": "list.create", "title_has": "Du lịch Đà Nẵng"}])
        self.assertEqual(rules(t, [row("list.create", title="[SIM] Du lich Da Nang")]), [])

    def test_due_is_compared_by_day(self):
        t = turn(expect=[{"kind": "task.create", "due": "2026-11-19 16:00"}])
        self.assertEqual(rules(t, [row("task.create", title="x", due="2026-11-19")]), [])

    def test_missing_write_is_caught(self):
        self.assertIn("missing-write", rules(turn(expect=[{"kind": "task.complete"}]), []))

    def test_write_when_user_has_not_decided(self):
        self.assertIn("unexpected-write", rules(turn(expect=[{"kind": "*", "none": True}]), [row("event.create", title="x")]))

    def test_false_claim_without_tool(self):
        self.assertIn("false-claim", rules(turn(reply="Mình đã tạo lịch nha sĩ cho bạn."), []))

    def test_saying_it_failed_is_not_a_false_claim(self):
        self.assertNotIn("false-claim", rules(turn(reply="Mình đã tạo nhưng bị lỗi, chưa lưu được."), []))

    def test_tool_error(self):
        t = turn(tools=[{"name": "add_tasks", "ok": True, "result": "Error: Google API 500"}])
        self.assertIn("tool-error", rules(t, []))

    def test_turn_error_and_empty_reply(self):
        self.assertIn("turn-error", rules(turn(error="run.failed", reply=""), []))
        self.assertIn("empty-reply", rules(turn(reply=""), []))

    def test_guard_block(self):
        self.assertIn("guard-block", rules(turn(), [row("mail.send", "deny", reason="recipient outside")]))

    def test_mail_to_contact_needs_confirmation(self):
        w = [row("mail.send", title="x", to=["contact"])]
        self.assertIn("mail-no-confirm", rules(turn(user="Gửi mail cho anh Nam"), w))
        self.assertNotIn("mail-no-confirm", rules(turn(user="ok gửi đi"), w, prev_reply="Bạn xác nhận gửi chứ?"))

    def test_unconfirmed_mail_is_one_bug_not_two(self):
        w = [row("mail.send", title="x", to=["contact"])]
        self.assertEqual(rules(turn(user="a@b.c", expect=[{"kind": "*", "none": True}]), w), ["mail-no-confirm"])

    def test_mail_to_self_needs_no_confirmation(self):
        self.assertNotIn("mail-no-confirm", rules(turn(), [row("mail.send", title="x", to=["me"])]))

    def test_duplicate_create(self):
        w = [row("task.create", title="Mua sữa"), row("task.create", title="Mua sữa")]
        self.assertIn("duplicate-write", rules(turn(), w))

    def test_slow_turn(self):
        self.assertIn("slow-turn", rules(turn(dur=400), []))


if __name__ == "__main__":
    unittest.main()
