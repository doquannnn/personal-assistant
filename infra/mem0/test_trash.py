"""infra/mem0/patch-trash.py: tool xoá / sửa của trợ lý lưu bản sao trước khi đổi ký ức."""
import importlib.util
import json
import pathlib
import tempfile
import types
import unittest

HERE = pathlib.Path(__file__).parent
spec = importlib.util.spec_from_file_location("mem0_patch_trash", HERE / "patch-trash.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

# The plugin 1.3.0 lines the patch anchors on, made runnable.
SRC = '''import json
import time
from pathlib import Path


def _load_config() -> dict:
    return {}


class P:
    def __init__(self, backend):
        self._backend = backend
        self.done = []

    def _ensure_owns_memory(self, memory_id):
        pass

    def _tool_update(self, args: dict) -> str:
        self._ensure_owns_memory(args["memory_id"])
        self.done.append("update")
        return "updated"

    def _tool_delete(self, args: dict) -> str:
        self._ensure_owns_memory(args["memory_id"])
        self.done.append("delete")
        return "deleted"
'''


def backend(points):
    client = types.SimpleNamespace(retrieve=lambda **kw: points)
    return types.SimpleNamespace(_memory=types.SimpleNamespace(
        vector_store=types.SimpleNamespace(client=client, collection_name="hermes")))


class Trash(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = pathlib.Path(self.tmp.name)
        self.ns = {}
        exec(mod.patch(SRC), self.ns)  # noqa: S102
        real = self.ns["_pa_trash_spool"]
        self.ns["_pa_trash_spool"] = lambda b, i, a: real(b, i, a, home=self.home)

    def test_idempotent(self):
        self.assertIsNone(mod.patch(mod.patch(SRC)))

    def test_refuses_other_plugin_version(self):
        with self.assertRaises(ValueError):
            mod.patch("import json\n")

    def test_copy_written_before_delete(self):
        pt = types.SimpleNamespace(id="m1", payload={"data": "x"}, vector=[0.1, 0.2])
        p = self.ns["P"](backend([pt]))
        self.assertEqual(p._tool_delete({"memory_id": "m1"}), "deleted")
        files = list((self.home / "pa-memory" / "spool").glob("*.json"))
        self.assertEqual(len(files), 1)
        d = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual((d["memory_id"], d["action"], d["payload"], d["vector"]), ("m1", "delete", {"data": "x"}, [0.1, 0.2]))

    def test_update_also_copies(self):
        pt = types.SimpleNamespace(id="m1", payload={"data": "x"}, vector=[0.1])
        self.ns["P"](backend([pt]))._tool_update({"memory_id": "m1"})
        d = json.loads(next((self.home / "pa-memory" / "spool").glob("*.json")).read_text(encoding="utf-8"))
        self.assertEqual(d["action"], "update")

    def test_no_copy_no_change(self):
        p = self.ns["P"](backend([]))
        with self.assertRaises(ValueError):
            p._tool_delete({"memory_id": "m1"})
        self.assertEqual(p.done, [])


if __name__ == "__main__":
    unittest.main()
