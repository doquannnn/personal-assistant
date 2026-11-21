"""Tests for pa-watch.py.  python3 -m unittest infra/test_pa_watch.py  (stdlib only)."""
import importlib.util
import json
import os
import pathlib
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_spec = importlib.util.spec_from_file_location("pa_watch", pathlib.Path(__file__).with_name("pa-watch.py"))
w = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(w)


def frame(event, data):
    return [f"event: {event}\n".encode(), f"data: {json.dumps(data)}\n".encode(), b"\n"]


DONE = frame("done", {})


class SseVerdict(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(w.sse_verdict(frame("assistant.delta", {"delta": "ok"}) + DONE), (True, "ok", ""))

    def test_completed_only(self):
        ok, text, _ = w.sse_verdict(frame("assistant.completed", {"content": "ok"}) + DONE)
        self.assertTrue(ok)
        self.assertEqual(text, "ok")

    def test_hermes_failed_run_is_a_failure(self):
        lines = frame("assistant.completed", {"content": ""}) + frame("run.failed", {}) + DONE
        self.assertEqual(w.sse_verdict(lines)[0], False)

    def test_error_then_done(self):
        ok, _, reason = w.sse_verdict(frame("error", {"message": "boom"}) + DONE)
        self.assertFalse(ok)
        self.assertIn("boom", reason)

    def test_empty_reply(self):
        self.assertEqual(w.sse_verdict(DONE), (False, "", "empty reply"))

    def test_cut_before_done(self):
        ok, text, reason = w.sse_verdict(frame("assistant.delta", {"delta": "nửa"}))
        self.assertFalse(ok)
        self.assertEqual(reason, "stream closed before done")

    def test_garbage_skipped(self):
        lines = [b"event: assistant.delta\n", b"data: {nope\n", b": keepalive\n"]
        lines += frame("assistant.delta", {"delta": "ok"}) + DONE
        self.assertTrue(w.sse_verdict(lines)[0])


class Alerts(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.sent = []
        self.a = w.Alerter(send=self.sent.append, clock=lambda: self.now, per_hour=3)

    def test_dedupe_per_signature(self):
        self.assertTrue(self.a.alert("x", sig="s"))
        self.assertFalse(self.a.alert("x", sig="s"))
        self.now += 6 * 3600 + 1
        self.assertTrue(self.a.alert("x", sig="s"))

    def test_hourly_cap(self):
        for i in range(5):
            self.a.alert(f"m{i}")
        self.assertEqual(len(self.sent), 3)
        self.now += 3601
        self.assertTrue(self.a.alert("later"))

    def test_canary_alerts_after_two_fails_and_on_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            w.DATA = pathlib.Path(d)
            cw = w.CanaryWatch(self.a)
            bad = {"ok": False, "reason": "HTTP 502", "seconds": 1}
            cw.record(bad, "tunnel")
            self.assertEqual(self.sent, [])  # one blip is not an outage
            cw.record(bad, "tunnel")
            self.assertEqual(len(self.sent), 1)
            self.assertIn("HTTP 502", self.sent[0])
            cw.record(bad, "tunnel")
            self.assertEqual(len(self.sent), 1)  # no spam while down
            cw.record({"ok": True, "reason": "", "seconds": 2.1}, "tunnel")
            self.assertEqual(len(self.sent), 2)
            self.assertIn("bình thường", self.sent[1])
            cw.record(bad, "tunnel")
            cw.record(bad, "tunnel")
            self.assertEqual(len(self.sent), 3)  # a new outage alerts again at once
            self.assertEqual(len((w.DATA / "canary.jsonl").read_text().splitlines()), 6)


class Reports(unittest.TestCase):
    def test_parse_rejects_junk(self):
        for raw in (b"", b"[]", b"{}", b'{"error": ""}', b"\xff"):
            self.assertIsNone(w.parse_report(raw))

    def test_parse_truncates(self):
        r = w.parse_report(json.dumps({"error": "e" * 9000, "stack": "s" * 9000}).encode())
        self.assertEqual(len(r["error"]), 2000)
        self.assertEqual(len(r["stack"]), 6000)

    def test_signature_ignores_numbers(self):
        a = w.parse_report(json.dumps({"kind": "flutter", "error": "RangeError: index 3 of 2",
                                       "stack": "#0 foo (a.dart:10:5)\n#1 bar (b.dart:3:1)"}).encode())
        b = w.parse_report(json.dumps({"kind": "flutter", "error": "RangeError: index 7 of 5",
                                       "stack": "#0 foo (a.dart:11:5)\n#1 bar (b.dart:3:1)"}).encode())
        c = w.parse_report(json.dumps({"kind": "flutter", "error": "StateError: x",
                                       "stack": "#0 foo (a.dart:10:5)"}).encode())
        self.assertEqual(w.report_signature(a), w.report_signature(b))
        self.assertNotEqual(w.report_signature(a), w.report_signature(c))


class ReportEndpoint(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        w.DATA = pathlib.Path(self.tmp.name)
        self.sent = []
        alerter = w.Alerter(send=self.sent.append)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), w.make_handler(alerter, lambda: ["main", "dev", None]))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}/_report"

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def post(self, body, key="main"):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        h = {"Content-Type": "application/json"}
        if key:
            h["Authorization"] = f"Bearer {key}"
        try:
            return urllib.request.urlopen(urllib.request.Request(self.url, data, h), timeout=5).status
        except urllib.error.HTTPError as e:
            e.close()
            return e.code

    def test_needs_a_known_key(self):
        self.assertEqual(self.post({"error": "x"}, key=None), 401)
        self.assertEqual(self.post({"error": "x"}, key="nope"), 401)
        self.assertEqual(self.post({"error": "x"}, key="None"), 401)

    def test_too_big_and_bad_body(self):
        self.assertEqual(self.post(b"x" * (w.MAX_REPORT + 1)), 413)
        self.assertEqual(self.post(b"not json"), 400)

    def test_stores_and_alerts_once_per_bug(self):
        r = {"kind": "flutter", "error": "Null check operator used on a null value",
             "stack": "#0 _ChatScreenState.build (chat_screen.dart:88:12)"}
        self.assertEqual(self.post(r, key="dev"), 204)
        self.assertEqual(self.post(r, key="dev"), 204)
        lines = (w.DATA / "reports.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Null check", self.sent[0])


class CtxEndpoint(ReportEndpoint):
    """GET /_ctx/<id>: key checked here, numbers from llm-proxy (faked)."""

    def setUp(self):
        super().setUp()
        self.fetched = []
        self._fetch = w.fetch_ctx
        w.fetch_ctx = lambda s, bind=False: self.fetched.append((s, bind)) or (
            200, b'{"used": 5, "total": 10}')

    def tearDown(self):
        w.fetch_ctx = self._fetch
        super().tearDown()

    def get(self, path, key="main"):
        h = {"Authorization": f"Bearer {key}"} if key else {}
        url = self.url.replace("/_report", path)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            e.close()
            return e.code, b""

    def test_ctx(self):
        self.assertEqual(self.get("/_ctx/pa_1", key=None)[0], 401)
        self.assertEqual(self.get("/_ctx/pa_1", key="nope")[0], 401)
        self.assertEqual(self.get("/_ctx/a%2F..", key="dev")[0], 400)
        self.assertEqual(self.get("/_ctx/pa_1", key="dev"), (200, b'{"used": 5, "total": 10}'))
        self.assertEqual(self.get("/_ctx/pa_1?bind=1", key="dev")[0], 200)
        self.assertEqual(self.fetched, [("pa_1", False), ("pa_1", True)])


class MemEndpoint(CtxEndpoint):
    """GET / PUT /_mem/<id>: the app's per-conversation mem0 switch, a flag file per id."""

    def setUp(self):
        super().setUp()
        self._root = w.MEM0_OFF
        w.MEM0_OFF = pathlib.Path(self.tmp.name) / "pa-mem0-off"

    def tearDown(self):
        w.MEM0_OFF = self._root
        super().tearDown()

    def put(self, path, body, key="main"):
        h = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        req = urllib.request.Request(self.url.replace("/_report", path), method="PUT",
                                     data=body if isinstance(body, bytes) else json.dumps(body).encode(),
                                     headers=h)
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            e.close()
            return e.code, b""

    def test_default_on_then_off_then_on(self):
        self.assertEqual(self.get("/_mem/pa_1"), (200, b'{"on": true}'))
        self.assertEqual(self.put("/_mem/pa_1", {"on": False}), (200, b'{"on": false}'))
        self.assertTrue((w.MEM0_OFF / "pa_1").is_file())
        self.assertEqual(self.get("/_mem/pa_1"), (200, b'{"on": false}'))
        self.assertEqual(self.get("/_mem/pa_2"), (200, b'{"on": true}'))
        self.assertEqual(self.put("/_mem/pa_1", {"on": True}), (200, b'{"on": true}'))
        self.assertFalse((w.MEM0_OFF / "pa_1").exists())
        self.assertEqual(self.put("/_mem/pa_1", {"on": True})[0], 200)  # already on

    def test_rejects(self):
        self.assertEqual(self.get("/_mem/pa_1", key=None)[0], 401)
        self.assertEqual(self.put("/_mem/pa_1", {"on": False}, key="nope")[0], 401)
        self.assertEqual(self.put("/_mem/..", {"on": False})[0], 400)
        self.assertEqual(self.put("/_mem/a%2F..", {"on": False})[0], 400)
        self.assertEqual(self.put("/_mem/pa_1", {"on": "no"})[0], 400)
        self.assertEqual(self.put("/_mem/pa_1", b"nope")[0], 400)
        self.assertFalse(w.MEM0_OFF.exists())


class Digest(unittest.TestCase):
    def test_unanswered_and_failed_turns(self):
        now = 10_000.0
        msgs = [
            {"role": "user", "content": "cũ", "timestamp": 10},
            {"role": "user", "content": "a", "timestamp": 9000},
            {"role": "assistant", "content": "", "timestamp": 9001},  # tool-call step, no text
            {"role": "assistant", "content": "trả lời a", "timestamp": 9002},
            {"role": "user", "content": "b", "timestamp": 9100},       # never answered
            {"role": "user", "content": "c", "timestamp": 9200, "display_kind": "failed_turn"},
            {"role": "user", "content": "d", "timestamp": 9300},
            {"role": "assistant", "content": "trả lời d", "timestamp": 9301},
            {"role": "user", "content": "đang chạy", "timestamp": now - 30},  # too recent to judge
        ]
        asked, bad = w.analyze_turns(msgs, since=1000, now=now)
        self.assertEqual(asked, 3)
        self.assertEqual([(q, why) for _, q, why in bad], [("b", "không có câu trả lời"), ("c", "failed_turn")])

    def test_speed_line(self):
        self.assertIsNone(w.speed_line([{"t": 1, "kind": "bg", "ttfb": 3.0, "prefill": 8000}]))
        turns = [{"t": 1, "kind": "agent", "ttfb": 0.4, "prefill": 40, "cached": 10600},
                 {"t": 2, "kind": "agent", "ttfb": 0.6, "prefill": 60, "cached": 10700},
                 {"t": 3, "kind": "agent", "ttfb": 31.0, "prefill": 10600, "cached": 0},
                 {"t": 4, "kind": "agent", "ttfb": None, "prefill": None}]
        line = w.speed_line(turns)
        self.assertIn("4 lượt gọi model", line)
        self.assertIn("p50 0.6 s", line)
        self.assertIn("1 lượt lạnh", line)
        self.assertIn("10600 token", line)
        self.assertNotIn("lạnh", w.speed_line(turns[:2]))

    def test_fetch_turns_unreachable(self):
        self.assertEqual(w.fetch_turns(0, base="http://127.0.0.1:9"), [])

    def test_errors_log(self):
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".log") as f:
            f.write("2020-01-01 00:00:00,1 ERROR old.logger: x\n"
                    f"{time.strftime('%Y-%m-%d %H:%M:%S')},5 ERROR aiohttp.server: Error handling\n"
                    f"{time.strftime('%Y-%m-%d %H:%M:%S')},6 WARNING agent: meh\n"
                    "Traceback (most recent call last):\n")
        try:
            c = w.scan_errors(f.name, since=time.time() - 3600)
            self.assertEqual(dict(c), {"aiohttp.server": 1})
        finally:
            os.unlink(f.name)

    def _log(self, text):
        f = tempfile.NamedTemporaryFile("w", delete=False, suffix=".log")
        f.write(text)
        f.close()
        self.addCleanup(os.unlink, f.name)
        return f.name

    def test_telegram_blips(self):
        t = lambda s: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - s))
        errs = self._log(
            f"{t(600)},1 ERROR telegram.ext: Network Retry Loop (Bootstrap delete Webhook): Timed out\n"
            f"{t(590)},2 ERROR gateway.run: Fatal telegram adapter error (telegram_network_error): x\n"
            f"{t(580)},3 ERROR telegram.ext.Updater: Error while calling `get_updates` one more time\n"
            f"{t(570)},4 ERROR hermes_plugins.platforms__telegram.adapter: [Telegram] Telegram "
            "updater.stop() did not finish before the network-recovery deadline\n"
            f"{t(560)},5 ERROR hermes_plugins.platforms__telegram.adapter: [Telegram] bad token\n")
        since = time.time() - 3600
        self.assertEqual(dict(w.scan_errors(errs, since)), {"hermes_plugins.platforms__telegram.adapter": 1})
        healed = self._log(f"{t(500)},1 INFO hermes_plugins.platforms__telegram.adapter: "
                           "[Telegram] Telegram polling recovered: getUpdates progressing\n")
        self.assertEqual(w.telegram_blips(errs, healed, since), (4, False))
        stale = self._log(f"{t(900)},1 INFO x: [Telegram] Telegram polling confirmed healthy\n")
        self.assertEqual(w.telegram_blips(errs, stale, since), (4, True))
        self.assertEqual(w.telegram_blips(errs, "/nonexistent", time.time()), (0, False))


if __name__ == "__main__":
    unittest.main()
