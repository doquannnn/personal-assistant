"""Context gauge bookkeeping in llm-proxy.py (python3 -m unittest test_llm_proxy)."""
import importlib.util
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location(
    "llm_proxy", pathlib.Path(__file__).with_name("llm-proxy.py"))
p = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(p)


class ContextUsed(unittest.TestCase):
    def test_timings_then_usage(self):
        self.assertEqual(p.context_used({"cache_n": 100, "prompt_n": 5, "predicted_n": 7}, None), 112)
        self.assertEqual(p.context_used(None, {"total_tokens": 9}), 9)
        self.assertIsNone(p.context_used(None, None))


class Binding(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.log = p.ContextLog(keep=3, clock=lambda: self.now)

    def test_bind_after_turn_then_lookup(self):
        self.log.record("gwk_a", 5000)
        self.assertIsNone(self.log.get("pa_1"))             # not bound yet
        self.assertEqual(self.log.get("pa_1", bind=True), 5000)
        self.log.record("gwk_b", 800)                      # another chat
        self.log.record("gwk_a", 6000)                     # pa_1's next turn
        self.assertEqual(self.log.get("pa_1"), 6000)       # follows its scope

    def test_stale_call_not_claimed(self):
        self.log.record("gwk_a", 5000)
        self.now += p.BIND_WINDOW + 1
        self.assertIsNone(self.log.get("pa_1", bind=True))

    def test_rebind_and_bounded(self):
        self.log.record("gwk_a", 1)
        self.log.get("pa_1", bind=True)
        self.log.record("gwk_z", 2)                        # e.g. a /new on the same chat
        self.assertEqual(self.log.get("pa_1", bind=True), 2)
        for i in range(5):
            self.log.record(f"s{i}", i)
        self.assertLessEqual(len(self.log.items), 3)


if __name__ == "__main__":
    unittest.main()
