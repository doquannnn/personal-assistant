import pathlib
import tempfile
import unittest

import bugs


def finding(**kw):
    return {"area": "calendar", "key": "wrong-start:event.create", "severity": "medium", "title": "Sai giờ", "source": "oracle",
            "session": "s", "turn": 1, "evidence": "15:00 thành 03:00", **kw}


class BugsTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = pathlib.Path(t.name)

    def test_same_bug_is_not_recorded_twice(self):
        a, s1 = bugs.add(finding(), "2026-11-18", self.d)
        b, s2 = bugs.add(finding(), "2026-11-19", self.d)
        self.assertEqual((a["id"], s1, s2), ("SIM-001", "new", "seen"))
        self.assertEqual((b["id"], b["count"], b["last_seen"]), ("SIM-001", 2, "2026-11-19"))
        self.assertEqual(len(bugs.load(self.d)), 1)

    def test_numbers_in_key_do_not_split_a_bug(self):
        bugs.add(finding(key="tool-error:Google API 500 at 12"), "d", self.d)
        bugs.add(finding(key="tool-error:Google API 503 at 99"), "d", self.d)
        self.assertEqual(len(bugs.load(self.d)), 1)

    def test_different_bugs_get_new_ids(self):
        bugs.add(finding(), "d", self.d)
        self.assertEqual(bugs.add(finding(key="other"), "d", self.d)[0]["id"], "SIM-002")

    def test_fixed_bug_seen_again_regresses(self):
        bugs.add(finding(), "d1", self.d)
        bugs.set_status("sim-001", "fixed", self.d)
        bug, state = bugs.add(finding(), "d2", self.d)
        self.assertEqual((state, bug["status"], bug["regressed_on"]), ("regressed", "regressed", "d2"))

    def test_severity_only_goes_up(self):
        bugs.add(finding(), "d", self.d)
        self.assertEqual(bugs.add(finding(severity="high"), "d", self.d)[0]["severity"], "high")
        self.assertEqual(bugs.add(finding(severity="low"), "d", self.d)[0]["severity"], "high")

    def test_markdown_is_written(self):
        bugs.add(finding(), "d", self.d)
        text = (self.d / "BUGS.md").read_text()
        self.assertIn("SIM-001", text)
        self.assertIn("15:00 thành 03:00", text)


if __name__ == "__main__":
    unittest.main()
