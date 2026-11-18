#!/usr/bin/env python3
"""Build the sim Hermes home: the app's config and SOUL.md, minus memory, web research and Telegram.

Starts from agent/hermes-config.example.yaml (no secrets in it). Safe to re-run: sessions are kept.
The .env is written from scratch on purpose: copying ~/.hermes/.env would bring TELEGRAM_BOT_TOKEN, and a
second gateway polling the same bot would steal the user's messages.
"""
import os
import pathlib
import secrets
import shutil

REPO = pathlib.Path(__file__).resolve().parents[2]
DATA = pathlib.Path(os.environ.get("SIM_DATA", pathlib.Path.home() / ".local/share/pa-simlife"))
PORT = 8652
EDITS = [
    ("api_server: [memory, mcp-research, mcp-gtasks, mcp-google, session_search]",
     "api_server: [mcp-gtasks, mcp-google, session_search]"),
    ("  provider: mem0\n", "  provider: ''\n  memory_enabled: false\n  user_profile_enabled: false\n"),
    ("url: http://127.0.0.1:8730/mcp", "url: http://127.0.0.1:8731/mcp"),
    ("url: http://127.0.0.1:8740/mcp", "url: http://127.0.0.1:8741/mcp"),
]


def config():
    text = (REPO / "agent/hermes-config.example.yaml").read_text(encoding="utf-8")
    for old, new in EDITS:
        if old not in text:
            raise SystemExit(f"hermes-config.example.yaml changed, update setup-home.py: {old!r}")
        text = text.replace(old, new)
    head, sep, rest = text.partition("  research:\n")
    if not sep or "  gtasks:\n" not in rest:
        raise SystemExit("hermes-config.example.yaml changed: mcp_servers.research not found")
    return head + "  gtasks:\n" + rest.split("  gtasks:\n", 1)[1]


def main():
    home = DATA / "home"
    (home / "memories").mkdir(parents=True, exist_ok=True)
    os.chmod(DATA, 0o700)
    (home / "config.yaml").write_text(config(), encoding="utf-8")
    shutil.copy(pathlib.Path.home() / ".hermes/SOUL.md", home / "SOUL.md")
    for f in ("USER.md", "MEMORY.md"):
        (home / "memories" / f).write_text("")
    key = DATA / "api_key"
    if not key.exists():
        key.touch(0o600)
        key.write_text(secrets.token_urlsafe(32))
    env = home / ".env"
    env.touch(0o600)
    env.write_text(f"API_SERVER_ENABLED=true\nAPI_SERVER_PORT={PORT}\nAPI_SERVER_KEY={key.read_text().strip()}\n")
    print(f"sim home ready: {home}")


if __name__ == "__main__":
    main()
