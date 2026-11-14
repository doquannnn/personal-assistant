#!/usr/bin/env python3
"""Bench-only shim for the memory providers' own LLM calls (fact extraction, profile, rerank).

    Mem0 / Supermemory  ->  127.0.0.1:8095/<tag>/v1/...  ->  llm-proxy 127.0.0.1:8080/v1/...

- Adds `reasoning_effort: "none"` to chat requests: llm-proxy then turns Gemma's thinking off.
  Without it every extraction call thinks first (~300 tokens, ~13 s at 23 t/s) because the
  provider SDKs send no reasoning option. Production would need the same (a side-call default).
- Logs every call as one JSON line (tag, path, prompt/predicted tokens, seconds) so the report
  can count how much GPU time each provider spends besides the chat itself.
- The first path segment is a free tag (`mem0`, `sm`) so the log says who called.

Stdlib only. Env: SIDE_PORT (8095), SIDE_UPSTREAM (127.0.0.1:8080), SIDE_LOG (path).
"""
import http.client
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("SIDE_PORT", "8095"))
UP_HOST, UP_PORT = os.environ.get("SIDE_UPSTREAM", "127.0.0.1:8080").split(":")
LOG = os.environ.get("SIDE_LOG", "/tmp/side-proxy.jsonl")


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _go(self):
        parts = self.path.split("/", 2)  # ['', tag, rest]
        tag, rest = (parts[1], "/" + parts[2]) if len(parts) == 3 and not parts[1].startswith("v1") else ("-", self.path)
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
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
        hdrs = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "content-length", "connection")}
        hdrs["Content-Length"] = str(len(body))
        t0 = time.time()
        c = http.client.HTTPConnection(UP_HOST, int(UP_PORT), timeout=900)
        c.request(self.command, rest, body if body else None, hdrs)
        r = c.getresponse()
        data = r.read()
        dt = time.time() - t0
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in ("transfer-encoding", "content-length", "connection"):
                self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        rec = {"t": round(t0, 2), "tag": tag, "path": rest, "kind": kind, "status": r.status, "secs": round(dt, 2)}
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

    do_POST = do_GET = _go


if __name__ == "__main__":
    print(f"side-proxy :{PORT} -> {UP_HOST}:{UP_PORT}, log {LOG}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
