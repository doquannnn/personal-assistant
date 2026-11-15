"""infra/mem0-patch-instructions.py: forwards oss.custom_instructions, idempotent, refuses other sources.

    python3 -m unittest discover -s infra -p 'test_*.py'
"""
import importlib.util
import pathlib
import unittest

HERE = pathlib.Path(__file__).parent
spec = importlib.util.spec_from_file_location("mem0_patch_instructions", HERE / "mem0-patch-instructions.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

# The lines of OSSBackend.__init__ (plugin 1.3.0) around the config dict, made runnable.
SRC = '''def build(oss_config, vector_store, _provider_block, LLM_PROVIDERS, EMBEDDER_PROVIDERS):
    if True:
        config = {"vector_store": vector_store, "llm": _provider_block("llm", LLM_PROVIDERS), "embedder": _provider_block("embedder", EMBEDDER_PROVIDERS), "version": "v1.1"}
        return config
'''


def build(src, oss):
    ns = {}
    exec(src, ns)
    return ns["build"](oss, {"provider": "qdrant"}, lambda name, _reg: oss.get(name, {}), {}, {})


class PatchTest(unittest.TestCase):
    def test_forwards_instructions(self):
        out = mod.patch(SRC)
        self.assertEqual(build(out, {"custom_instructions": "only user facts"})["custom_instructions"],
                         "only user facts")

    def test_absent_or_empty_key_changes_nothing(self):
        out = mod.patch(SRC)
        for oss in ({}, {"custom_instructions": ""}, {"custom_instructions": None}):
            self.assertEqual(build(out, oss), build(SRC, oss))

    def test_idempotent(self):
        self.assertIsNone(mod.patch(mod.patch(SRC)))

    def test_refuses_unknown_source(self):
        with self.assertRaises(ValueError):
            mod.patch("config = {}\n")

    def test_instructions_file(self):
        text = (HERE / "mem0-instructions.txt").read_text().strip()
        self.assertTrue(text)
        self.assertIn('{"memory": []}', text)  # the empty answer mem0's extraction prompt expects


if __name__ == "__main__":
    unittest.main()
