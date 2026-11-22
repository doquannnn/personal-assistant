"""Context gauge bookkeeping and AUTO classify in llm-proxy.py (python3 -m unittest test_llm_proxy)."""
import importlib.util
import json
import pathlib
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_spec = importlib.util.spec_from_file_location(
    "llm_proxy", pathlib.Path(__file__).with_name("llm-proxy.py"))
p = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(p)


class TimeStamp(unittest.TestCase):
    def test_weekday_and_next_seven_days(self):  # SIM-023, SIM-027, SIM-028
        import datetime
        s = p.time_stamp(datetime.datetime(2026, 11, 22, 3, 47))  # a Sunday
        self.assertEqual(s, "[Giờ hiện tại: 03:47 CN 22/11/2026 | 7 ngày tới: T2 23/11, T3 24/11, "
                            "T4 25/11, T5 26/11, T6 27/11, T7 28/11, CN 29/11]")
        self.assertRegex(s, p._INJECTED_RE)

    def test_injected_once(self):
        import datetime
        body = {"messages": [{"role": "user", "content": "chiều mai họp"}]}
        p.inject_time(body, datetime.datetime(2026, 12, 30, 9, 5))
        p.inject_time(body, datetime.datetime(2026, 12, 30, 9, 6))
        c = body["messages"][0]["content"]
        self.assertEqual(c.count("[Giờ hiện tại:"), 1)
        self.assertIn("09:05 T4 30/12/2026 | 7 ngày tới: T5 31/12, T6 01/01,", c)


class ContextUsed(unittest.TestCase):
    def test_timings_then_usage(self):
        self.assertEqual(p.context_used({"cache_n": 100, "prompt_n": 5, "predicted_n": 7}, None), 112)
        self.assertEqual(p.context_used(None, {"total_tokens": 9}), 9)
        self.assertIsNone(p.context_used(None, None))


class Turns(unittest.TestCase):
    def test_prefill_of(self):
        self.assertEqual(p.prefill_of({"prompt_n": 40, "cache_n": 10000}), (40, 10000))
        self.assertIsNone(p.prefill_of(None))
        self.assertIsNone(p.prefill_of({"prompt_n": "x"}))

    def test_log_bounded_and_filtered(self):
        now = [100.0]
        log = p.TurnLog(keep=2, clock=lambda: now[0])
        log.add("agent", 0.5, (40, 10000))
        now[0] = 200.0
        log.add("bg", None, None)
        now[0] = 300.0
        log.add("agent", 31.2, (10600, 0))
        rows = log.since(0)
        self.assertEqual([r["t"] for r in rows], [200.0, 300.0])           # oldest dropped
        self.assertEqual(log.since(250), [{"t": 300.0, "kind": "agent", "ttfb": 31.2,
                                           "prefill": 10600, "cached": 0}])
        self.assertIsNone(rows[0]["prefill"])


class StatsEndToEnd(unittest.TestCase):
    """A streamed agent call through the real handler against a fake llama-server."""

    def test_call_is_logged_with_prefill(self):
        sse = (b'data: {"choices":[{"index":0,"delta":{"content":"hi"}}]}\n\n'
               b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}],'
               b'"timings":{"cache_n":10000,"prompt_n":42,"predicted_n":3}}\n\n'
               b'data: [DONE]\n\n')

        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(sse)))
                self.end_headers()
                self.wfile.write(sse)

        up = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        px = ThreadingHTTPServer(("127.0.0.1", 0), p.Handler)
        old = p.UP_HOST, p.UP_PORT, p.TURNS
        p.UP_HOST, p.UP_PORT, p.TURNS = "127.0.0.1", str(up.server_address[1]), p.TurnLog()
        for srv in (up, px):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{px.server_address[1]}"
            body = json.dumps({"stream": True, "tools": [{"type": "function"}],
                               "messages": [{"role": "user", "content": "chào"}]}).encode()
            req = urllib.request.Request(base + "/v1/chat/completions", data=body,
                                         headers={"Content-Type": "application/json",
                                                  p.SESSION_HEADER: "gwk_x"})
            with urllib.request.urlopen(req, timeout=5) as r:
                self.assertIn(b'"content":"hi"', r.read())
            with urllib.request.urlopen(base + "/_stats?since=0", timeout=5) as r:
                turns = json.loads(r.read())["turns"]
            self.assertEqual(len(turns), 1)
            self.assertEqual((turns[0]["kind"], turns[0]["prefill"], turns[0]["cached"]),
                             ("agent", 42, 10000))
            self.assertIsNotNone(turns[0]["ttfb"])
            with urllib.request.urlopen(base + f"/_stats?since={time.time() + 60}", timeout=5) as r:
                self.assertEqual(json.loads(r.read())["turns"], [])
        finally:
            px.shutdown(); up.shutdown(); px.server_close(); up.server_close()
            p.UP_HOST, p.UP_PORT, p.TURNS = old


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

    def test_state_for_background_jobs(self):
        self.fg.enter()
        self.assertEqual(self.fg.state()["inflight"], 1)
        self.fg.leave()
        self.now[0] += 30
        self.assertEqual(self.fg.state(), {"inflight": 0, "quiet": 30.0})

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
