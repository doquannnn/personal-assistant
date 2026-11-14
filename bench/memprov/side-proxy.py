#!/usr/bin/env python3
"""Bench-only shim between the bench Hermes / memory providers and llm-proxy (127.0.0.1:8080).

    bench Hermes chat   ->  127.0.0.1:8095/agent/v1/...  ->  llm-proxy /v1/...   (passed through, streamed)
    Mem0 / Supermemory  ->  127.0.0.1:8095/<tag>/v1/...  ->  llm-proxy /v1/...   (thinking off, logged,
                                                                                 optionally deferred)

- Provider chat requests get `reasoning_effort: "none"`: llm-proxy then turns Gemma's thinking off.
  The provider SDKs send no reasoning option, so every extraction call would think first.
- Every call is logged as one JSON line (tag, path, tokens, seconds, how long it was held) so the
  report can count the GPU time a provider spends besides the chat itself.
- SIDE_IDLE > 0 = "provider only when the user is not chatting": a provider request is held until
  no `agent` request is in flight and the last one ended SIDE_IDLE seconds ago, so extraction
  never queues in front of (or evicts the prompt cache during) a conversation. 0 = no holding.
- GET /_status -> {"agent_inflight", "held", "provider_inflight", "idle_for"}: suite.py waits on it before probing.

Stdlib only. Env: SIDE_PORT (8095), SIDE_UPSTREAM (127.0.0.1:8080), SIDE_LOG (path), SIDE_IDLE (0).
"""
import http.client
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("SIDE_PORT", "8095"))
UP_HOST, UP_PORT = os.environ.get("SIDE_UPSTREAM", "127.0.0.1:8080").split(":")
LOG = os.environ.get("SIDE_LOG", "/tmp/side-proxy.jsonl")
IDLE = float(os.environ.get("SIDE_IDLE", "0"))

_cv = threading.Condition()
_state = {"agent": 0, "held": 0, "provider": 0, "last_agent_end": 0.0}


def _idle_for():
    return 0.0 if _state["agent"] else time.time() - _state["last_agent_end"]


def _wait_until_idle():
    """Block a provider request until the chat has been quiet for IDLE seconds."""
    with _cv:
        _state["held"] += 1
        try:
            while _state["agent"] or time.time() - _state["last_agent_end"] < IDLE:
                left = IDLE - (time.time() - _state["last_agent_end"])
                _cv.wait(timeout=max(0.5, left) if not _state["agent"] else None)
        finally:
            _state["held"] -= 1


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _json(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _go(self):
        if self.path == "/_status":
            with _cv:
                return self._json({"agent_inflight": _state["agent"], "held": _state["held"],
                                   "provider_inflight": _state["provider"],
                                   "idle_for": round(_idle_for(), 1), "idle_needed": IDLE})
        parts = self.path.split("/", 2)  # ['', tag, rest]
        tag, rest = (parts[1], "/" + parts[2]) if len(parts) == 3 and not parts[1].startswith("v1") else ("-", self.path)
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        hdrs = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "content-length", "connection")}
        if tag == "agent":
            return self._agent(rest, body, hdrs)
        kind = "other"
        if body and rest.endswith("/chat/completions"):
            try:
                d = json.loads(body)
                d["reasoning_effort"] = "none"
                d.pop("reasoning", None)
                body = json.dumps(d).encode()
                kind = "chat"
            except ValueError:
                pass
        elif rest.endswith("/embeddings"):
            kind = "embed"
        t_in = time.time()
        if IDLE > 0 and kind == "chat":
            _wait_until_idle()
        hdrs["Content-Length"] = str(len(body))
        t0 = time.time()
        with _cv:
            _state["provider"] += 1
        try:
            c = http.client.HTTPConnection(UP_HOST, int(UP_PORT), timeout=900)
            c.request(self.command, rest, body if body else None, hdrs)
            r = c.getresponse()
            data = r.read()
        finally:
            with _cv:
                _state["provider"] -= 1
        dt = time.time() - t0
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in ("transfer-encoding", "content-length", "connection"):
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        rec = {"t": round(t0, 2), "tag": tag, "path": rest, "kind": kind, "status": r.status, "secs": round(dt, 2),
               "held": round(t0 - t_in, 1)}
        try:
            j = json.loads(data)
            tm = j.get("timings") or {}
            u = j.get("usage") or {}
            rec.update(prompt=tm.get("prompt_n", u.get("prompt_tokens")), cached=tm.get("cache_n"),
                       predicted=tm.get("predicted_n", u.get("completion_tokens")))
        except ValueError:
            pass
        with open(LOG, "a") as fh:
            fh.write(json.dumps(rec) + "\n")

    def _agent(self, rest, body, hdrs):
        """The chat itself: untouched, streamed chunk by chunk, counted as 'user is chatting'."""
        with _cv:
            _state["agent"] += 1
        try:
            hdrs["Content-Length"] = str(len(body))
            c = http.client.HTTPConnection(UP_HOST, int(UP_PORT), timeout=900)
            c.request(self.command, rest, body if body else None, hdrs)
            r = c.getresponse()
            self.send_response(r.status)
            for k, v in r.getheaders():
                if k.lower() not in ("transfer-encoding", "content-length", "connection"):
                    self.send_header(k, v)
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            while True:
                chunk = r.read1(65536)
                if not chunk:
                    break
                self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
        finally:
            with _cv:
                _state["agent"] -= 1
                _state["last_agent_end"] = time.time()
                _cv.notify_all()

    do_POST = do_GET = _go


if __name__ == "__main__":
    print(f"side-proxy :{PORT} -> {UP_HOST}:{UP_PORT}, log {LOG}, idle {IDLE}s", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
