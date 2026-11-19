"""Tests for pa-heal.py.  python3 -m unittest infra/test_pa_heal.py  (stdlib only)."""
import importlib.util
import pathlib
import unittest

_spec = importlib.util.spec_from_file_location("pa_heal", pathlib.Path(__file__).with_name("pa-heal.py"))
h = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(h)

AGENT = {"Id": "new"}


def c(service, mode, restart="unless-stopped"):
    return {"Config": {"Labels": {h.SERVICE: service}},
            "HostConfig": {"NetworkMode": mode, "RestartPolicy": {"Name": restart}}}


class StaleServices(unittest.TestCase):
    def test_all_attached(self):
        self.assertEqual(h.stale_services(AGENT, [c("llm-proxy", "container:new"), c("mcp", "container:new")]), [])

    def test_old_agent(self):
        # 19/11: agent + mcp tạo lại, proxy vẫn ở namespace cũ.
        self.assertEqual(h.stale_services(AGENT, [c("mcp", "container:new"), c("llm-proxy", "container:old")]),
                         ["llm-proxy"])

    def test_both_sorted(self):
        self.assertEqual(h.stale_services(AGENT, [c("mcp", "container:old"), c("llm-proxy", "container:old")]),
                         ["llm-proxy", "mcp"])

    def test_own_network_ignored(self):
        self.assertEqual(h.stale_services(AGENT, [c("web", "personal-assistant_default"), c("llm", "bridge")]), [])

    def test_one_shot_ignored(self):
        self.assertEqual(h.stale_services(AGENT, [c("llm-warmup", "container:old", restart="no")]), [])


if __name__ == "__main__":
    unittest.main()
