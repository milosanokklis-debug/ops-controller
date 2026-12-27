"""The agent-kit marketplace lives in this checkout (docs/kit.md): its layout, the names the hub's roles use, and the
kit-core SessionStart hook in hub sessions."""
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT_VERSION = "0.25.0"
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


class CodebaseMapNoteTest(unittest.TestCase):
    def test_step4_agents_are_sent_to_the_map_that_setup_installs(self):
        """The map moved from graphify to CodeGraph: no instruction or installer text may name the old tool."""
        files = subprocess.run(["git", "ls-files", "-z", "agents", "agents-src", "skills", "plugins/kit-code", "opsctl",
                                "install.sh", ".claude-plugin"], cwd=ROOT, capture_output=True, text=True,
                               check=True).stdout.split("\0")
        bad = []
        for rel in filter(None, files):
            with open(os.path.join(ROOT, rel), "rb") as f:
                if b"graphify" in f.read().lower():
                    bad.append(rel)
        self.assertEqual(bad, [])

    def test_step4_the_skill_says_how_to_ask_refresh_and_check_the_map(self):
        with open(os.path.join(ROOT, "plugins", "kit-code", "skills", "code-graph", "SKILL.md")) as f:
            skill = f.read()
        for want in (".codegraph/", "codegraph callers", "codegraph impact", "codegraph explore", "codegraph sync .",
                     "confirm", "codegraph install"):
            self.assertIn(want, skill)
        self.assertLess(len(skill.split()), 300)


class NoOldKitTest(unittest.TestCase):
    def test_step6_only_the_changelog_kit_doc_tests_and_the_guard_constant_name_the_old_repo(self):
        old = "new" + "_ai_setup"
        files = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True,
                               check=True).stdout.split("\0")
        bad = []
        for rel in filter(None, files):
            if rel in ("CHANGELOG.md", "docs/kit.md") or rel.startswith("tests/"):
                continue
            path = os.path.join(ROOT, rel)
            if not os.path.isfile(path):
                continue
            with open(path, "rb") as f:
                lines = f.read().decode("utf-8", "replace").splitlines()
            bad += ["%s:%d" % (rel, i) for i, ln in enumerate(lines, 1) if old in ln and
                    not (rel == "opsctl/setup.py" and ln.startswith("OLD_KIT = "))]
        self.assertEqual(bad, [])


class KitDocTest(unittest.TestCase):
    def test_step8_kit_doc_lists_the_leftovers_and_update_doc_sends_nobody_to_the_old_setup(self):
        with open(os.path.join(ROOT, "docs", "kit.md")) as f:
            doc = f.read()
        for w in ("agent-kit.sh", "projects/ops-controller", "kit-dir", "plugins/", "agent-kit-ab", "agent-kit-v2",
                  "ded6a716c091", "bump"):
            self.assertIn(w, doc)
        with open(os.path.join(ROOT, "docs", "update.md")) as f:
            upd = f.read()
        self.assertNotIn("new" + "_ai_setup", upd)
        self.assertIn("docs/kit.md", upd)


class SuperviseHookTest(unittest.TestCase):
    """Step 2: hub sessions (OPSCTL_JOB_ID set) get no agent-kit.sh line; interactive sessions still do."""

    def hook(self, **env):
        with tempfile.TemporaryDirectory() as t:
            kit = os.path.join(t, "kit")
            os.makedirs(kit)
            open(os.path.join(kit, "agent-kit.sh"), "w").close()
            os.makedirs(os.path.join(t, "state", "agent-kit"))
            with open(os.path.join(t, "state", "agent-kit", "kit-dir"), "w") as f:
                f.write(kit + "\n")
            e = {k: v for k, v in os.environ.items() if k != "OPSCTL_JOB_ID"}
            e.update(XDG_STATE_HOME=os.path.join(t, "state"), **env)
            event = {"hook_event_name": "SessionStart", "cwd": t, "session_id": "s1", "agent_type": "ops-builder"}
            p = subprocess.run([sys.executable, os.path.join(ROOT, "plugins", "kit-core", "scripts", "supervise-hook.py")],
                               input=json.dumps(event), env=e, capture_output=True, text=True, timeout=30)
            self.assertEqual(p.returncode, 0, p.stderr)
            return p.stdout

    def test_step2_hub_session_gets_no_controller_line(self):
        self.assertNotIn("agent-kit.sh", self.hook(OPSCTL_JOB_ID="x"))

    def test_step2_interactive_session_keeps_the_controller_line(self):
        self.assertIn("agent-kit.sh", self.hook())


if __name__ == "__main__":
    unittest.main()
