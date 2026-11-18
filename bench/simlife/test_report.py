import unittest

import report
import simlib

DAY = "2026-11-18"


def row(kind, title="[SIM] Mua sữa", actor="assistant", decision="allow", day=DAY, **kw):
    return {"kind": kind, "title": title, "actor": actor, "decision": decision, "day": day, **kw}


def bug(i, severity="high", status="open", **kw):
    return {"id": f"SIM-00{i}", "title": f"Lỗi {i}", "severity": severity, "status": status, "new_on": None, "regressed_on": None,
            "last_seen": "2026-11-01", **kw}


def build(rows=(), night=None, bugs=(), truth=None):
    return report.build(DAY, list(rows), night if night is not None else {"status": "ok", "turns": 12, "minutes": 90}, list(bugs), truth, "2026-11-19")


class ReportTest(unittest.TestCase):
    def test_counts_and_strips_tag(self):
        t = build([row("task.create"), row("task.complete"), row("event.create", "[SIM] Nha sĩ", start="2026-11-20T15:00:00+07:00")])
        self.assertIn("Tạo mới: 1", t)
        self.assertIn("Nha sĩ (20/11 15:00)", t)
        self.assertNotIn("[SIM]", t)

    def test_only_this_day_and_only_allowed_actions(self):
        t = build([row("mail.send", "[SIM] Cũ", day="2026-11-17"), row("mail.send", "[SIM] Bị chặn", decision="deny")])
        self.assertNotIn("Cũ", t)
        self.assertNotIn("Bị chặn", t)

    def test_truth_reader_actions_are_not_counted(self):
        self.assertNotIn("Đã đọc", build([row("mail.read", actor="truth")]))

    def test_injected_mail_counts_as_agent_mail(self):
        self.assertIn("Đã gửi: 1", build([row("mail.send", actor="sim")]))

    def test_missing_night_is_reported(self):
        self.assertIn("không có lần chạy", report.build(DAY, [], None, [], None, "2026-11-19"))

    def test_failure_reason_is_shown(self):
        self.assertIn("token hết hạn", build(night={"status": "failed", "reason": "token hết hạn"}))

    def test_overdue(self):
        truth = {"tasks": [{"title": "Nộp báo cáo", "status": "needsAction", "due": "2026-11-10"},
                           {"title": "Đã xong", "status": "completed", "due": "2026-11-10"}]}
        t = build(truth=truth)
        self.assertIn("Đang quá hạn: 1", t)
        self.assertNotIn("Đã xong", t)

    def test_bug_groups(self):
        t = build(bugs=[bug(1, new_on=DAY), bug(2, "low", "regressed", regressed_on=DAY), bug(3, "medium", last_seen=DAY), bug(4, status="fixed")])
        self.assertIn("1 mới · 1 tái phát · 3 đang mở", t)
        self.assertIn("🔴 SIM-001", t)
        self.assertNotIn("SIM-004", t)

    def test_long_report_is_split_within_telegram_limit(self):
        parts = simlib.split_message("\n".join(f"dòng {i} " + "x" * 80 for i in range(300)) + "\n" + "y" * 9000)
        self.assertGreater(len(parts), 2)
        self.assertTrue(all(len(p) <= 3900 for p in parts))


if __name__ == "__main__":
    unittest.main()
