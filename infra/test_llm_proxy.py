"""Context gauge bookkeeping and AUTO classify in llm-proxy.py (python3 -m unittest test_llm_proxy)."""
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


class Classify(unittest.TestCase):
    MEM = ("<memory-context>\n[System note: The following is recalled memory context, NOT new user input.]\n\n"
           "## Mem0 Memory\n" + "\n".join(f"- Sự thật số {i} về người dùng, khá dài dòng." for i in range(20))
           + "\n</memory-context>")

    def test_recalled_memory_not_counted(self):
        self.assertEqual(p.classify("Vợ mình tên gì?\n\n" + self.MEM), "basic")
        self.assertEqual(p.classify("Vợ mình tên gì?\n\n" + self.MEM + "\n\n[Giờ hiện tại: 10:00 15/11/2026]"),
                         "basic")

    def test_question_itself_still_counts(self):
        self.assertEqual(p.classify("Tại sao trời xanh? Giải thích chi tiết.\n\n" + self.MEM), "complex")
        self.assertEqual(p.classify("Giải thích Kubernetes là gì.\n\n" + self.MEM), "moderate")

    def test_unclosed_block_dropped(self):
        self.assertEqual(p.classify("Chào bạn\n\n<memory-context>\n" + "x" * 900), "basic")


class BackgroundLane(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        self.fg = p.Foreground(clock=lambda: self.now[0])

    def test_quiet_goes_now(self):
        self.assertEqual(self.fg.wait_idle(idle=20, max_wait=300), 0)

    def test_gives_up_after_max_wait(self):
        self.fg.enter()  # a chat that never ends
        real_wait = self.fg.cv.wait

        def tick(timeout=None):
            self.now[0] += timeout
            return real_wait(0)
        self.fg.cv.wait = tick
        self.assertGreaterEqual(self.fg.wait_idle(idle=20, max_wait=300), 300)

    def test_waits_for_quiet_after_chat(self):
        self.fg.enter()
        self.fg.leave()
        real_wait = self.fg.cv.wait

        def tick(timeout=None):
            self.now[0] += timeout
            return real_wait(0)
        self.fg.cv.wait = tick
        held = self.fg.wait_idle(idle=20, max_wait=300)
        self.assertGreaterEqual(held, 20)
        self.assertLess(held, 300)


if __name__ == "__main__":
    unittest.main()
