"""infra/memkeep/report.py: số liệu đánh giá từ nhật ký."""
import unittest

from report import summarize


class Report(unittest.TestCase):
    def test_rates_by_type_and_restores(self):
        events = [
            {"t": 1, "event": "scan", "seconds": 60, "llm_calls": 4, "llm_ms": 8000, "llm_ms_max": 3000, "errors": 1,
             "prompt_tokens": 900, "completion_tokens": 100, "proposals": {"duplicate": 2, "conflict": 1}},
            {"t": 2, "event": "decision", "type": "duplicate", "decision": "approve", "proposal": "p1"},
            {"t": 3, "event": "decision", "type": "duplicate", "decision": "dismiss", "proposal": "p2"},
            {"t": 4, "event": "decision", "type": "conflict", "decision": "stale", "proposal": "p3"},
            {"t": 5, "event": "restore", "proposal": "p1", "proposal_type": "duplicate"},
            {"t": 6, "event": "restore", "proposal": None, "proposal_type": None},
        ]
        got = summarize(events, {"not_user_fact": 3})
        self.assertEqual(got["theo_loại"]["duplicate"]["tỷ_lệ_duyệt"], 0.5)
        self.assertEqual(got["theo_loại"]["duplicate"]["khôi_phục_sau_duyệt"], 1)
        self.assertIsNone(got["theo_loại"]["conflict"]["tỷ_lệ_duyệt"])
        self.assertEqual(got["theo_loại"]["not_user_fact"]["đang_chờ"], 3)
        self.assertEqual(got["đề_xuất_mỗi_lần_quét"], 3)
        self.assertEqual(got["token_mỗi_lần_quét"], 1000)
        self.assertEqual(got["ms_lâu_nhất_một_lượt_llm"], 3000)
        self.assertEqual(got["khôi_phục_sau_duyệt"], 1, "khôi phục ký ức tự xoá không tính là đề xuất sai")

    def test_empty_journal(self):
        got = summarize([], {})
        self.assertEqual((got["số_lần_quét"], got["đề_xuất_mỗi_lần_quét"]), (0, None))


if __name__ == "__main__":
    unittest.main()
