#!/usr/bin/env python3
"""Patch for the Mem0 Hermes plugin (catalog 1.3.0): per-conversation off switch.

The app's memory toggle (icon above the composer) turns mem0 off for one conversation: pa-watch
(PUT /_mem/<id>) leaves an empty file named after the Hermes session id in
<home>/pa-mem0-off/. For such a session the plugin then recalls nothing (prefetch), stores nothing
(sync_turn) and refuses its mem0_* tools. USER.md / MEMORY.md (built-in memory) are not touched.
Compression continues a conversation in a child session (parent_session_id in state.db), so the
parents of the session are checked too.

    mem0-patch-toggle.py <home>/plugins/mem0/__init__.py      (idempotent; run by infra/mem0.sh)
"""
import pathlib
import sys

MARK = "pa patch (infra/mem0-patch-toggle.py)"

HELPER = '''# pa patch (infra/mem0-patch-toggle.py): the app's per-conversation memory switch.
_PA_OFF_ID = __import__("re").compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}")


def _pa_home():
    try:
        from hermes_constants import get_hermes_home
        return Path(get_hermes_home())
    except Exception:
        return Path(__file__).resolve().parents[2]


def _pa_mem0_off(session_id: str = "", home=None) -> bool:
    """True when the user turned mem0 off for this conversation (or the one it was compressed from)."""
    import sqlite3
    if not session_id:
        try:
            from gateway.session_context import get_session_env
            session_id = get_session_env("HERMES_SESSION_ID") or ""
        except Exception:
            session_id = ""
    home = Path(home) if home else _pa_home()
    flags = home / "pa-mem0-off"
    try:
        if not session_id or not any(flags.iterdir()):
            return False
    except OSError:
        return False
    db, sid = None, session_id
    try:
        for _ in range(16):
            if not _PA_OFF_ID.fullmatch(sid):
                return False
            if (flags / sid).is_file():
                return True
            if db is None:
                db = sqlite3.connect(f"file:{home / 'state.db'}?mode=ro", uri=True, timeout=2)
            row = db.execute("SELECT parent_session_id FROM sessions WHERE id = ?", (sid,)).fetchone()
            if not row or not row[0]:
                return False
            sid = row[0]
    except Exception:
        return False
    finally:
        if db is not None:
            db.close()
    return False


_PA_OFF_TOOL = ("Mem0 is turned off by the user for this conversation: do not call mem0 tools again "
                "here; answer without long-term memory.")


'''

# (anchor, text inserted right after it)
HOOKS = [
    ('    def on_turn_start(self, turn_number: int, message: str, **kwargs) -> None:\n',
     '        if _pa_mem0_off():  # pa patch (infra/mem0-patch-toggle.py)\n            return\n'),
    ('        """Recall memories for the CURRENT question with a short hot-path wait."""\n',
     '        if _pa_mem0_off(session_id):  # pa patch (infra/mem0-patch-toggle.py)\n            return ""\n'),
    ('        """Send the turn to Mem0 for server-side fact extraction (non-blocking)."""\n',
     '        if _pa_mem0_off(session_id):  # pa patch (infra/mem0-patch-toggle.py)\n            return\n'),
    ('    def handle_tool_call(self, tool_name: str, args: dict, **kwargs) -> str:\n',
     '        if _pa_mem0_off():  # pa patch (infra/mem0-patch-toggle.py)\n'
     '            return json.dumps({"error": _PA_OFF_TOOL})\n'),
]
HELPER_ANCHOR = "def _load_config() -> dict:\n"


def patch(src):
    """Patched source, or None when already patched. ValueError when the plugin is not 1.3.0."""
    if MARK in src:
        return None
    for anchor in [HELPER_ANCHOR, "import json\n", "from pathlib import Path\n"] + [a for a, _ in HOOKS]:
        if src.count(anchor) != 1:
            raise ValueError(f"anchor not found once: {anchor.strip()}")
    src = src.replace(HELPER_ANCHOR, HELPER + HELPER_ANCHOR, 1)
    for anchor, add in HOOKS:
        src = src.replace(anchor, anchor + add, 1)
    return src


if __name__ == "__main__":
    p = pathlib.Path(sys.argv[1])
    try:
        out = patch(p.read_text())
    except ValueError as e:
        sys.exit(f"__init__.py does not look like plugin 1.3.0 ({e}); not patched")
    if out is None:
        print("already patched")
    else:
        p.write_text(out)
        print("patched", p)
