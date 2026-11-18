#!/usr/bin/env python3
"""The real gtasks + google MCP servers (image pa-mcp), with every Google call going through guard.py."""
import os
import runpy
import sys

sys.path[:0] = ["/app/mcp_servers/google", "/sim"]
import google_api  # noqa: E402
import google_client  # noqa: E402
import guard  # noqa: E402

gate = guard.Guard(google_api.urllib_http, os.environ["SIM_GUARD_DIR"], actor="assistant")
_Google = google_client.Google
google_client.Google = lambda *a, **kw: _Google(*a, http=gate.http, **kw)

sys.argv = ["main.py", "gtasks", "google"]
runpy.run_path("/app/mcp_servers/main.py", run_name="__main__")
