"""infra/memkeep/scan.py: job chỉ đề xuất, kiểm tra kết quả LLM, chạy tiếp sau khi bị ngắt."""
import tempfile
import unittest

import fakes
from fakes import Crash, FakeQdrant, point
from keeper import DAY, Keeper, member_of
from scan import SCAN_EVERY, Scanner, check_pair, check_single


def m(pid, text):
    return {"id": pid, "text": text, "hash": pid, "created_at": "2026-11-01", "updated_at": "2026-11-01"}


class FakeLlm:
    """Trả lời theo `pair` / `single`; đếm số lần gọi."""

    def __init__(self, pair=None, single=None):
        self.pair = pair or (lambda user: {"verdict": "keep_both", "keep": "", "merged": "", "reason": "khác", "evidence": []})
        self.single = single or (lambda user: {"items": []})
        self.calls = 0
        self.crash_at = None
        self.idle = True

    def ready(self, quiet=90):
        return self.idle

    def __call__(self, system, user, schema, max_tokens=400):
        self.calls += 1
        if self.crash_at == self.calls:
            raise Crash("tắt máy")
        fn = self.pair if "A (lưu" in user else self.single
        return fn(user), {"prompt_tokens": 100, "completion_tokens": 20}


DUP = {"verdict": "duplicate", "keep": "B", "merged": "", "reason": "cùng một sự thật", "evidence": ["A", "B"]}


class Checks(unittest.TestCase):
    A, B = m("a", "Người dùng sống ở Thủ Đức"), m("b", "Người dùng hiện sống ở Thủ Đức")

    def test_duplicate_ok(self):
        self.assertEqual(check_pair(DUP, self.A, self.B)["keep_id"], "b")

    def test_different_numbers_are_not_duplicates(self):
        a, b = m("a", "Người dùng bay đi Đà Nẵng ngày 20/11"), m("b", "Người dùng bay đi Đà Nẵng ngày 25/12")
        self.assertIsNone(check_pair(DUP, a, b))

    def test_different_names_are_not_duplicates(self):
        a, b = m("a", "Người dùng có con chó tên Bông"), m("b", "Người dùng có con chó tên Mực")
        self.assertIsNone(check_pair(DUP, a, b))

    def test_keeps_the_side_with_more_detail(self):
        a, b = m("a", "Người dùng sinh năm 1998 ở Huế"), m("b", "Người dùng sinh năm 1998")
        self.assertEqual(check_pair(dict(DUP, keep="B"), a, b)["keep_id"], "a")

    def test_merge_with_new_fact_is_dropped(self):
        out = dict(DUP, merged="Người dùng sống ở Thủ Đức từ năm 2020")
        self.assertIsNone(check_pair(out, self.A, self.B)["merged_text"])

    def test_merge_using_known_words_is_kept(self):
        a, b = m("a", "Người dùng thích cà phê đen"), m("b", "Người dùng thích cà phê")
        out = dict(DUP, keep="A", merged="Người dùng thích cà phê đen mỗi sáng")
        self.assertIsNone(check_pair(out, a, b)["merged_text"])
        self.assertEqual(check_pair(dict(out, merged="Thích cà phê đen"), a, b)["merged_text"], "Thích cà phê đen")

    def test_conflict_never_picks_a_side(self):
        out = {"verdict": "conflict", "keep": "A", "merged": "x", "reason": "nơi ở khác nhau", "evidence": ["A", "B"]}
        got = check_pair(out, self.A, m("b", "Người dùng sống ở Dĩ An"))
        self.assertEqual((got["type"], got["keep_id"], got["merged_text"]), ("conflict", None, None))

    def test_needs_reason_evidence_and_known_verdict(self):
        self.assertIsNone(check_pair(dict(DUP, reason=" "), self.A, self.B))
        self.assertIsNone(check_pair(dict(DUP, evidence=["A"]), self.A, self.B))
        self.assertIsNone(check_pair(dict(DUP, verdict="delete"), self.A, self.B))
        self.assertIsNone(check_pair(dict(DUP, verdict="unsure"), self.A, self.B))
        self.assertIsNone(check_pair("không phải JSON", self.A, self.B))

    def test_single_rejects_unknown_ref(self):
        refs = {"M1": self.A}
        self.assertIsNone(check_single({"ref": "M9", "verdict": "not_user_fact", "reason": "x"}, refs))
        self.assertIsNone(check_single({"ref": "M1", "verdict": "unsure", "reason": "x"}, refs))
        self.assertEqual(check_single({"ref": "M1", "verdict": "not_user_fact", "reason": "x"}, refs)["evidence"], ["a"])


class Job(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = 1_800_000_000.0
        same = fakes.embed("sống ở Thủ Đức")
        self.q = FakeQdrant([point("a", "Người dùng sống ở Thủ Đức", vector=same),
                             point("b", "Người dùng hiện sống ở Thủ Đức", vector=same),
                             point("c", "Thông số Oppo Find X10: pin 6000 mAh"),
                             point("d", "Người dùng nuôi một con chó")])
        self.k = self.open()

    def open(self):
        return Keeper(self.tmp.name, self.q, fakes.embed, clock=lambda: self.now)

    def junk(self, user):
        ref = next(line.split(":")[0] for line in user.splitlines() if "Oppo" in line) if "Oppo" in user else "M1"
        return {"items": [{"ref": ref, "verdict": "not_user_fact", "reason": "thông số sản phẩm"}] if "Oppo" in user else []}

    def test_scan_only_proposes_never_writes(self):
        llm = FakeLlm(pair=lambda u: DUP, single=self.junk)
        self.assertEqual(Scanner(self.k, llm, lambda: self.now).tick(), "done")
        self.assertEqual(self.q.writes, [])
        self.assertEqual(len(self.q.points), 4)
        self.assertEqual(sorted(p["type"] for p in self.k.list_proposals()), ["duplicate", "not_user_fact"])

    def test_crash_midway_resumes_without_duplicates(self):
        llm = FakeLlm(pair=lambda u: DUP, single=self.junk)
        llm.crash_at = 2
        with self.assertRaises(Crash):
            Scanner(self.k, llm, lambda: self.now).tick()
        first = len(self.k.list_proposals())
        k2 = self.open()
        llm2 = FakeLlm(pair=lambda u: DUP, single=self.junk)
        self.assertEqual(Scanner(k2, llm2, lambda: self.now).tick(), "done")
        got = k2.list_proposals()
        self.assertEqual(len({(p["type"], tuple(sorted(x["id"] for x in p["members"]))) for p in got}), len(got))
        self.assertEqual(sorted(p["type"] for p in got), ["duplicate", "not_user_fact"])
        self.assertEqual(first, 1, "nhóm đầu đã được lưu trước khi tắt máy")
        self.assertEqual(llm2.calls, 1, "chỉ làm lại nhóm chưa xong")
        self.assertEqual(k2.db.execute("SELECT COUNT(*) FROM scans").fetchone()[0], 1)

    def test_yields_to_chat_and_continues(self):
        llm = FakeLlm()
        s = Scanner(self.k, llm, lambda: self.now)
        calls = {"n": 0}
        real = llm.ready
        def flip(quiet=90):
            calls["n"] += 1
            return calls["n"] <= 2 and real()
        llm.ready = flip
        self.assertEqual(s.tick(), "paused")
        llm.ready = real
        self.assertEqual(s.tick(), "done")

    def test_does_not_start_while_chat_busy(self):
        llm = FakeLlm()
        llm.idle = False
        self.assertIsNone(Scanner(self.k, llm, lambda: self.now).tick())
        self.assertEqual(llm.calls, 0)

    def test_runs_again_only_after_24h_and_skips_reviewed(self):
        llm = FakeLlm()
        s = Scanner(self.k, llm, lambda: self.now)
        self.assertEqual(s.tick(), "done")
        n = llm.calls
        self.now += SCAN_EVERY - 60
        self.assertIsNone(s.tick())
        self.now += 120
        self.assertEqual(s.tick(), "done")
        self.assertEqual(llm.calls, n, "nội dung không đổi thì không hỏi LLM lại")

    def test_changed_memory_is_reviewed_again(self):
        llm = FakeLlm()
        s = Scanner(self.k, llm, lambda: self.now)
        s.tick()
        n = llm.calls
        self.q.points["d"] = point("d", "Người dùng nuôi hai con chó")
        self.now += DAY + 1
        s.tick()
        self.assertGreater(llm.calls, n)

    def test_bad_llm_json_is_skipped(self):
        def bad(user):
            raise ValueError("JSON hỏng")
        llm = FakeLlm(pair=bad, single=bad)
        self.assertEqual(Scanner(self.k, llm, lambda: self.now).tick(), "done")
        self.assertEqual(self.k.list_proposals(), [])

    def test_dismissed_stays_dismissed(self):
        llm = FakeLlm(single=self.junk)
        s = Scanner(self.k, llm, lambda: self.now)
        s.tick()
        p = self.k.list_proposals()[0]
        self.k.dismiss(p["id"], p["fingerprint"])
        self.k.db.execute("DELETE FROM reviewed")
        self.now += DAY + 1
        s.tick()
        self.assertEqual(self.k.list_proposals(), [])

    def test_relearned_memory_becomes_proposal_not_deletion(self):
        self.k.delete_memory("d", member_of(self.q.points["d"])["hash"])
        self.now += 3600
        again = point("e", "Người dùng nuôi một con chó", created="2027-06-01T00:00:00+00:00")
        self.q.points["e"] = again
        writes = len(self.q.writes)
        Scanner(self.k, FakeLlm(), lambda: self.now).tick()
        self.assertEqual(len(self.q.writes), writes)
        self.assertIn("e", self.q.points)
        self.assertEqual([p["type"] for p in self.k.list_proposals()], ["relearned"])

    def test_old_similar_memory_is_not_relearned(self):
        self.k.delete_memory("a", member_of(self.q.points["a"])["hash"])
        Scanner(self.k, FakeLlm(), lambda: self.now).tick()
        self.assertEqual(self.k.list_proposals(), [], "b có trước khi a bị xoá nên không phải học lại")


if __name__ == "__main__":
    unittest.main()
