#!/usr/bin/env python3
"""Prime llama-server's prompt cache right after Hermes starts.

The app's first message otherwise pays for prefilling Hermes' whole system prompt +
tool schemas (~5K tokens, 10-25s on the 780M). This sends one throwaway turn through
the Hermes API exactly like the app does (same platform, same toolset, thinking off),
so the prefix lands in the slot / --cache-ram cache, then deletes the session.

Run by pa-llm-warmup.service after hermes-gateway starts. Stdlib only.
"""
import json
import pathlib
import sys
import time
import urllib.error
import urllib.request
import uuid

HERMES = "http://127.0.0.1:8642"
LLM = "http://127.0.0.1:8080/health"
KEY = (pathlib.Path.home() / ".config/personal-assistant/api_key").read_text().strip()


def call(method, path, body=None, timeout=30):
    h = {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"}
    data = json.dumps(body).encode() if body is not None else None
    return urllib.request.urlopen(urllib.request.Request(HERMES + path, data, h, method=method), timeout=timeout)


def wait_ok(url, deadline, auth=False):
    while time.time() < deadline:
        try:
            h = {"Authorization": f"Bearer {KEY}"} if auth else {}
            urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=5).read()
            return True
        except (urllib.error.URLError, OSError):
            time.sleep(2)
    return False


def warm_once():
    sid = f"warmup-{uuid.uuid4().hex[:12]}"
    try:
        # Title must be unique in Hermes: a fixed "warmup" left behind by a killed run (DELETE never
        # ran) made every later warmup fail with 400 invalid_title.
        call("POST", "/api/sessions", {"id": sid, "title": sid, "source": "api_server"}).read()
        call("POST", f"/api/sessions/{sid}/chat",
             {"message": "ping", "model_options": {"reasoning": {"enabled": False}}}, timeout=600).read()
    finally:
        try:
            call("DELETE", f"/api/sessions/{sid}").read()
        except (urllib.error.URLError, OSError):
            pass


def main():
    deadline = time.time() + 300
    # Started together with hermes-gateway on a restart, so the old instance may still be
    # answering (or draining: HTTP 500 runtime_draining). Retry until a turn goes through.
    time.sleep(3)
    while time.time() < deadline:
        if not (wait_ok(LLM, deadline) and wait_ok(HERMES + "/v1/models", deadline, auth=True)):
            break
        t0 = time.time()
        try:
            warm_once()
            print(f"warmup: prompt cache primed in {time.time() - t0:.1f}s", flush=True)
            return 0
        except (urllib.error.URLError, OSError) as e:
            print(f"warmup: not ready yet ({e}), retrying", flush=True)
            time.sleep(3)
    print("warmup: llama-server/Hermes not ready, giving up", flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
