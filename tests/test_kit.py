"""The agent-kit marketplace lives in this checkout (docs/kit.md): its layout, the names the hub's roles use, and the
kit-core SessionStart hook in hub sessions."""
import glob
import json
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT_VERSION = "0.21.0"
LOCAL = ("kit-core", "kit-code", "kit-design", "kit-stack")


def load(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return json.load(f)


class MarketplaceTest(unittest.TestCase):
    def test_step1_marketplace_is_agent_kit_and_local_sources_match_their_plugin_json(self):
        m = load(".claude-plugin", "marketplace.json")
        self.assertEqual(m["name"], "agent-kit")
        self.assertEqual(m["metadata"]["version"], KIT_VERSION)
        local = {p["name"]: p for p in m["plugins"] if isinstance(p["source"], str)}
        self.assertEqual(sorted(local), sorted(LOCAL))
        for name, p in local.items():
            pj = load(p["source"], ".claude-plugin", "plugin.json")
            self.assertEqual(pj["name"], name)
            self.assertEqual(pj["version"], KIT_VERSION, name)
            self.assertEqual(p["version"], KIT_VERSION, name)
        for name in ("taste-skill", "vercel-react-skills"):
            self.assertIn(name, {p["name"] for p in m["plugins"]})

    def test_step1_every_kit_name_the_hub_uses_resolves(self):
        files = [os.path.join(ROOT, "opsctl", "agents.py")] + glob.glob(os.path.join(ROOT, "agents", "*.md")) + \
            glob.glob(os.path.join(ROOT, "skills", "**", "*"), recursive=True)
        names = set()
        for p in files:
            if os.path.isfile(p):
                with open(p) as f:
                    names |= set(re.findall(r"\b(kit-(?:core|code|design)):([a-z0-9-]+)", f.read()))
        self.assertIn(("kit-code", "runner"), names)
        for plugin, name in sorted(names):
            base = os.path.join(ROOT, "plugins", plugin)
            self.assertTrue(os.path.isfile(os.path.join(base, "agents", name + ".md")) or
                            os.path.isfile(os.path.join(base, "skills", name, "SKILL.md")),
                            "%s:%s does not resolve in plugins/" % (plugin, name))


if __name__ == "__main__":
    unittest.main()
