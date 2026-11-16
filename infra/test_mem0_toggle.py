"""infra/mem0-patch-toggle.py: per-conversation mem0 off switch (app memory toggle).

    python3 -m unittest discover -s infra -p 'test_*.py'
"""
import importlib.util
import pathlib
import sqlite3
import tempfile
import unittest

HERE = pathlib.Path(__file__).parent
spec = importlib.util.spec_from_file_location("mem0_patch_toggle", HERE / "mem0-patch-toggle.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

# The plugin 1.3.0 lines the patch anchors on, made runnable.
SRC = '''import json
from pathlib import Path


def _load_config() -> dict:
    return {}


class P:
    calls = []

    def on_turn_start(self, turn_number: int, message: str, **kwargs) -> None:
        self.calls.append("turn")

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        """Recall memories for the CURRENT question with a short hot-path wait."""
        return "recalled"

    def sync_turn(self, user_content: str, assistant_content: str, *, session_id: str = "") -> None:
        """Send the turn to Mem0 for server-side fact extraction (non-blocking)."""
        self.calls.append("sync")

    def handle_tool_call(self, tool_name: str, args: dict, **kwargs) -> str:
        return "tool ok"
'''


class Toggle(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = pathlib.Path(self.tmp.name)
        (self.home / "pa-mem0-off").mkdir()
        db = sqlite3.connect(self.home / "state.db")
        db.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, parent_session_id TEXT)")
        db.executemany("INSERT INTO sessions VALUES (?, ?)",
                       [("pa_1", None), ("pa_1_child", "pa_1"), ("pa_2", None)])
        db.commit()
        db.close()
        ns = {}
        exec(mod.patch(SRC), ns)
        self.ns = ns
        # Point the patched module at the temp home (no Hermes here).
        ns["_pa_home"] = lambda: self.home

    def tearDown(self):
        self.tmp.cleanup()

    def off(self, sid):
        (self.home / "pa-mem0-off" / sid).touch()

    def test_on_by_default(self):
        p = self.ns["P"]()
        p.calls = []
        self.assertEqual(p.prefetch("q", session_id="pa_1"), "recalled")
        p.sync_turn("u", "a", session_id="pa_1")
        self.assertEqual(p.calls, ["sync"])

    def test_off_skips_recall_store_and_tools(self):
        self.off("pa_1")
        p = self.ns["P"]()
        p.calls = []
        self.assertEqual(p.prefetch("q", session_id="pa_1"), "")
        p.sync_turn("u", "a", session_id="pa_1")
        self.assertEqual(p.calls, [])
        # Other conversations keep memory.
        self.assertEqual(p.prefetch("q", session_id="pa_2"), "recalled")

    def test_compressed_child_inherits_off(self):
        self.off("pa_1")
        self.assertTrue(self.ns["_pa_mem0_off"]("pa_1_child"))
        self.assertFalse(self.ns["_pa_mem0_off"]("pa_2"))

    def test_tool_and_turn_start_use_bound_session(self):
        self.off("pa_1")
        p = self.ns["P"]()
        p.calls = []
        # No Hermes gateway module here: no bound session id → memory stays on.
        self.assertEqual(p.handle_tool_call("mem0_search", {}), "tool ok")
        self.assertFalse(self.ns["_pa_mem0_off"]("../pa_1"))

    def test_idempotent_and_refuses_other_source(self):
        self.assertIsNone(mod.patch(mod.patch(SRC)))
        with self.assertRaises(ValueError):
            mod.patch("import json\n")


if __name__ == "__main__":
    unittest.main()
