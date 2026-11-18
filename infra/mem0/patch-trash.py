#!/usr/bin/env python3
"""Patch for the Mem0 Hermes plugin (catalog 1.3.0): the assistant's delete/update go through the trash.

mem0_delete and mem0_update change qdrant directly. With this patch the plugin first writes the whole
point (payload + vector) to <home>/pa-memory/spool/; memkeep (infra/memkeep) moves it into the trash, so
the old version can be restored for 30 days. If the copy cannot be written the tool fails and the memory
is left as it was.

    patch-trash.py <home>/plugins/mem0/__init__.py      (idempotent; run by infra/mem0.sh)
"""
import pathlib
import sys

MARK = "pa patch (infra/mem0/patch-trash.py)"

HELPER = '''# pa patch (infra/mem0/patch-trash.py): keep a restorable copy before the assistant changes a memory.
def _pa_trash_spool(backend, memory_id: str, action: str, home=None) -> None:
    import os
    import uuid
    if home is None:
        from hermes_constants import get_hermes_home
        home = get_hermes_home()
    store = backend._memory.vector_store
    points = store.client.retrieve(collection_name=store.collection_name, ids=[memory_id],
                                   with_payload=True, with_vectors=True)
    if not points:
        raise ValueError(f"Memory not found: {memory_id}")
    spool = Path(home) / "pa-memory" / "spool"
    spool.mkdir(parents=True, exist_ok=True)
    name = f"{time.time_ns()}-{uuid.uuid4().hex}.json"
    tmp = spool / f"{name}.tmp"
    tmp.write_text(json.dumps({"memory_id": str(points[0].id), "action": action, "payload": points[0].payload,
                               "vector": points[0].vector}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, spool / name)


'''

HOOKS = [
    ('    def _tool_update(self, args: dict) -> str:\n        self._ensure_owns_memory(args["memory_id"])\n',
     '        _pa_trash_spool(self._backend, args["memory_id"], "update")  # pa patch (infra/mem0/patch-trash.py)\n'),
    ('    def _tool_delete(self, args: dict) -> str:\n        self._ensure_owns_memory(args["memory_id"])\n',
     '        _pa_trash_spool(self._backend, args["memory_id"], "delete")  # pa patch (infra/mem0/patch-trash.py)\n'),
]
HELPER_ANCHOR = "def _load_config() -> dict:\n"


def patch(src):
    """Patched source, or None when already patched. ValueError when the plugin is not 1.3.0."""
    if MARK in src:
        return None
    for anchor in [HELPER_ANCHOR, "import json\n", "import time\n", "from pathlib import Path\n"] + [a for a, _ in HOOKS]:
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
