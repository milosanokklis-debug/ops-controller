"""ui-forge: the large UI kit's hub Builder (site and page redesigns). Routing through qualify and agents.py."""
import os
import re
import unittest

from opsctl import agents
from tests import test_jobcli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SID = "0b0e7a4e-6f5c-4a43-9d47-2f3c1c9a8e11"
FORGE_DENY = ["Bash(curl*)", "Bash(*curl *)", "Bash(wget*)", "Bash(*wget *)"]


def job(**kw):
    j = {"id": "j7", "lane": "personal", "repo": "me/app", "title": "Redesign", "prompt": "New look",
         "state": "approved", "tier": "opus", "agent": "ui-forge", "handoff": "h", "progress": [], "questions": []}
    j.update(kw)
    return j


def deny_rules(j):
    argv = agents.command("builder", j, cwd="/wt", session_id=SID, env={}).argv
    return argv, argv[argv.index("--disallowedTools") + 1:]


class QualifyTest(test_jobcli.Case):
    def test_AC_1_1_qualify_stores_ui_forge(self):
        self.qualifying()
        hf = os.path.join(self.sd, "handoff.md")
        with open(hf, "w") as f:
            f.write("# Handoff\n")
        rc, out = self.run_("qualifier", "qualify", "--handoff-file", hf, "--brief", "b", "--tier", "opus",
                            "--mode", "critical", "--reasoning", "site redesign", "--agent", "ui-forge")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["agent"], "ui-forge")


class CommandTest(unittest.TestCase):
    def test_AC_1_2_listener_starts_ui_forge(self):
        j = job()
        self.assertIsNone(agents.builder_gap(j))
        argv, _ = deny_rules(j)
        self.assertEqual(argv[argv.index("--agent") + 1], "ui-forge")
        self.assertEqual(argv[argv.index("--model") + 1], "opus")
        self.assertIn("You are the ui-forge for hub job j7", agents.prompt("builder", j))

    def test_AC_1_4_ui_forge_session_denies_curl_and_wget(self):
        _, rules = deny_rules(job())
        for r in FORGE_DENY + agents.SECRET_DENY:
            self.assertIn(r, rules)
        _, crit = deny_rules(job(mode="critical"))
        for r in FORGE_DENY + agents.MERGE_DENY:
            self.assertIn(r, crit)
        _, other = deny_rules(job(agent="ops-builder"))
        for r in FORGE_DENY:
            self.assertNotIn(r, other)


class QualifierRoutingTest(unittest.TestCase):
    def test_AC_1_3_qualifier_routes_redesigns_to_ui_forge(self):
        with open(os.path.join(ROOT, "agents", "qualifier.md")) as f:
            text = " ".join(f.read().split())
        self.assertIn("<ops-builder|ui-builder|ui-forge|local-builder>", text)
        m = re.search(r"`ui-forge` (when|for) [^.]*\.", text)
        self.assertIsNotNone(m, "no `ui-forge` routing line")
        line = m.group(0)
        for w in ("new site", "new page", "redesign", "generated"):
            self.assertIn(w, line)
        self.assertRegex(text, r"`ui-builder` [^.]*small")


class InstallTest(unittest.TestCase):
    def test_AC_5_1_setup_installs_ui_forge_for_both_lane_users(self):
        import argparse
        import io
        import tempfile
        from opsctl.setup import Setup
        want = ["agents/ui-forge%s.md" % r for r in ("", "-director", "-assets", "-builder", "-critic", "-fx")]
        want += ["skills/ui-forge/" + p for p in ("SKILL.md", "references/assets.md", "references/rubric.md",
                                                  "tools/gen-import.mjs", "tools/asset-check.mjs", "tools/gates.sh",
                                                  "tools/lib/cdp.mjs", "tools/lib/gen-check.mjs")]
        for user in ("agent", "work"):
            with tempfile.TemporaryDirectory() as home:
                s = Setup(argparse.Namespace(dry_run=False), {"HOME": home, "USER": user, "PATH": "/bin"},
                          io.StringIO(), here=ROOT)
                s.agents()
                s.skills()
                for rel in want:
                    got = os.path.join(home, ".claude", rel)
                    self.assertTrue(os.path.isfile(got), "%s: %s" % (user, rel))
                    with open(got) as f, open(os.path.join(ROOT, rel)) as src:
                        self.assertEqual(f.read(), src.read(), "%s: %s" % (user, rel))
