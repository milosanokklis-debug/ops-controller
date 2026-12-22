"""Every Builder, Qualifier and Devops agent points to the hub guide, once."""
import importlib.util
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POINTER = "How the hub works: `opsctl docs guide`."


def sync_agents():
    spec = importlib.util.spec_from_file_location("sync", os.path.join(ROOT, "scripts", "sync-agent-sections.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.AGENTS


class PointerTest(unittest.TestCase):
    def test_each_agent_has_the_line_once(self):
        for name in sync_agents() + ("local-builder.md", "devops.md", "qualifier.md", "project-qualifier.md"):
            with open(os.path.join(ROOT, "agents", name), encoding="utf-8") as f:
                self.assertEqual(f.read().count(POINTER), 1, name)


if __name__ == "__main__":
    unittest.main()
