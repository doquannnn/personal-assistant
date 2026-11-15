#!/usr/bin/env python3
"""Patch for the Mem0 Hermes plugin (catalog 1.3.0): pass `custom_instructions` to mem0.

mem0 (mem0ai 2.2.1) appends `MemoryConfig.custom_instructions` to its fact-extraction prompt as
"## Custom Instructions" (highest priority). The plugin builds the mem0 config from
`mem0.json` -> `oss` with only vector_store / llm / embedder, so the key never reaches mem0.
This forwards `oss.custom_instructions`; infra/mem0.sh fills it from infra/mem0-instructions.txt
(store facts about the user, not what the assistant looked up).

    mem0-patch-instructions.py <home>/plugins/mem0/_backend.py   (idempotent; run by infra/mem0.sh)
"""
import pathlib
import sys

MARK = "pa patch (infra/mem0-patch-instructions.py)"
OLD = '''"embedder": _provider_block("embedder", EMBEDDER_PROVIDERS), "version": "v1.1"}
'''
NEW = OLD + f'''        # {MARK}: mem0.json oss.custom_instructions -> mem0
        if oss_config.get("custom_instructions"):
            config["custom_instructions"] = str(oss_config["custom_instructions"])
'''


def patch(s: str) -> str | None:
    """Patched source, or None when it already is. ValueError when it is not plugin 1.3.0."""
    if MARK in s:
        return None
    if s.count(OLD) != 1:
        raise ValueError("OSSBackend.__init__ does not look like plugin 1.3.0; not patched")
    return s.replace(OLD, NEW, 1)


if __name__ == "__main__":
    p = pathlib.Path(sys.argv[1])
    try:
        out = patch(p.read_text())
    except ValueError as e:
        sys.exit(str(e))
    if out is None:
        print("already patched")
    else:
        p.write_text(out)
        print("patched", p)
