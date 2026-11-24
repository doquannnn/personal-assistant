"""The signed-in Google client shared by the two MCP servers of this directory: "google" (Gmail +
Calendar, server.py) and "gtasks" (Google Tasks, tasks_server.py). One login for both:
infra/google-auth.py writes credentials.json + token.json into PA_GOOGLE_DIR (/data, read-only).
"""
import datetime
import json
import os
import pathlib

from google_api import AuthError, Google, user_typed

DIR = pathlib.Path(os.environ.get("PA_GOOGLE_DIR", "/data"))
TZ = os.environ.get("TZ", "UTC")
# Hermes' state.db (read-only): gmail_send checks there that the user typed the confirm code.
STATE_DB = os.environ.get("PA_HERMES_STATE", "/hermes/state.db")
NOT_CONNECTED = ("Google (Gmail, Calendar, Tasks) is not connected yet. Tell the user to run on the server "
                 "machine: python3 infra/google-auth.py")

_client = {"g": None, "mtime": None}


def log(msg):
    print(f"{datetime.datetime.now():%H:%M:%S} {msg}", flush=True)


def client():
    """Re-read token.json when it changes (re-login without restarting the container).
    `.scopes` on the result: the scopes the user granted (empty set = not recorded)."""
    tok = DIR / "token.json"
    try:
        mtime = tok.stat().st_mtime
    except FileNotFoundError:
        raise AuthError(NOT_CONNECTED)
    if _client["g"] is None or _client["mtime"] != mtime:
        c = json.loads((DIR / "credentials.json").read_text())
        c = c.get("installed") or c.get("web")
        t = json.loads(tok.read_text())
        g = Google(c["client_id"], c["client_secret"], t["refresh_token"], TZ, user_said=user_typed(STATE_DB))
        g.scopes = set((t.get("scope") or "").split())
        _client["g"], _client["mtime"] = g, mtime
    return _client["g"]
