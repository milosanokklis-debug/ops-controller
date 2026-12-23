"""ui-forge and ui-builder are deleted: opsctl neither offers nor starts them, and setup removes the installed copies."""
import argparse
import io
import os
import re
import subprocess
import tempfile
import unittest

from opsctl import agents
from opsctl.setup import Setup
from tests import test_jobcli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RETIRED = ("ui-forge", "ui-builder")
OLD_FILES = ["agents/ui-builder.md", "agents/ui-forge.md"] + [
    "agents/ui-forge-%s.md" % r for r in ("director", "assets", "builder", "critic", "fx")] + [
    "skills/ui-forge/SKILL.md", "skills/ui-forge/tools/lib/cdp.mjs", "skills/ui-change/SKILL.md"]
OWN_FILES = ["agents/ui-forge-notes.md", "skills/mine/SKILL.md"]
NET_DENY = ["Bash(curl*)", "Bash(*curl *)", "Bash(wget*)", "Bash(*wget *)"]


class ListenerTest(unittest.TestCase):
    def test_a_job_on_a_retired_agent_does_not_start(self):
        for name in RETIRED:
            with self.subTest(agent=name):
                j = {"id": "j7", "repo": "me/app", "agent": name, "tier": "opus", "mode": "light"}
                self.assertIn(name, agents.builder_gap(j) or "")
                with self.assertRaises(ValueError):
                    agents.command("builder", j, cwd="/wt", session_id="0b0e7a4e-6f5c-4a43-9d47-2f3c1c9a8e11", env={})

    def test_manager_and_planner_still_have_no_curl_or_wget(self):
        for deny in (agents.MANAGER_DENY, agents.PLANNER_DENY):
            self.assertLessEqual(set(NET_DENY), set(deny))


class QualifyTest(test_jobcli.Case):
    def test_qualify_refuses_a_retired_agent(self):
        self.qualifying()
        handoff = os.path.join(self.sd, "handoff.md")
        with open(handoff, "w") as f:
            f.write(test_jobcli.GOOD_HANDOFF)
        for name in RETIRED:
            rc, out = self.run_("qualifier", "qualify", "--handoff-file", handoff, "--brief", "b", "--tier", "opus",
                                "--mode", "light", "--reasoning", "r", *test_jobcli.EST, "--agent", name)
            self.assertEqual(rc, 2, out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "qualifying")


class SetupTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        for rel in OLD_FILES + OWN_FILES:
            os.makedirs(os.path.dirname(self.path(rel)), exist_ok=True)
            with open(self.path(rel), "w") as f:
                f.write("old\n")

    def path(self, rel):
        return os.path.join(self.home, ".claude", rel)

    def setup_agents_and_skills(self, dry_run=False):
        out = io.StringIO()
        s = Setup(argparse.Namespace(dry_run=dry_run), {"HOME": self.home, "USER": "u", "PATH": "/bin"}, out, here=ROOT)
        s.agents()
        s.skills()
        return out.getvalue()

    def test_setup_removes_only_the_retired_files(self):
        self.setup_agents_and_skills()
        self.assertEqual([r for r in OLD_FILES if os.path.exists(self.path(r))], [])
        for gone in ("skills/ui-forge", "skills/ui-change"):
            self.assertFalse(os.path.exists(self.path(gone)))
        for rel in OWN_FILES + ["agents/ops-builder.md", "agents/ui-layout.md", "skills/ui-stages/art-direction.md",
                                "skills/ui-stages/tools/shoot.mjs", "skills/ui-stages/tools/lib/cdp.mjs"]:
            self.assertTrue(os.path.isfile(self.path(rel)), rel)
        self.assertNotIn("removed", self.setup_agents_and_skills())

    def test_a_linked_skill_loses_the_link_and_keeps_its_target(self):
        target = os.path.join(self.home, "elsewhere")
        os.rename(self.path("skills/ui-change"), target)
        os.symlink(target, self.path("skills/ui-change"))
        self.setup_agents_and_skills()
        self.assertFalse(os.path.lexists(self.path("skills/ui-change")))
        self.assertTrue(os.path.isfile(os.path.join(target, "SKILL.md")))

    def test_dry_run_only_prints_them(self):
        out = self.setup_agents_and_skills(dry_run=True)
        for rel in ("agents/ui-builder.md", "agents/ui-forge-fx.md", "skills/ui-forge", "skills/ui-change"):
            self.assertIn("would remove: " + self.path(rel), out)
        self.assertEqual([r for r in OLD_FILES if not os.path.exists(self.path(r))], [])


class LeftoverNamesTest(unittest.TestCase):
    """The old names stay only in setup's removal list, the sweep prefixes and the qa catalog entries taken from ui-forge."""

    SEARCHED = ("agents", "agents-src", "skills", "opsctl", "scripts", "plugins", "README.md", "docs/design.md",
                "docs/owner-steps.md", "docs/handoff-template.md", "docs/hub")
    ALLOWED = {"opsctl/setup.py": r"(?s)\nRETIRED = \{.*?\}\n", "opsctl/sweep.py": r'ui-forge-(?=[",])'}

    def test_no_other_file_names_a_retired_agent_or_skill(self):
        listed = subprocess.run(["git", "ls-files", "-z", "--", *self.SEARCHED], cwd=ROOT, capture_output=True, text=True,
                                check=True).stdout.split("\0")
        paths = [p for p in listed if p and not p.startswith("skills/ui-stages/catalog/qa/")]
        self.assertIn("agents/builder.md", paths)
        found = []
        for path in paths:
            with open(os.path.join(ROOT, path), encoding="utf-8", errors="replace") as f:
                text = f.read()
            if path in self.ALLOWED:
                text = re.sub(self.ALLOWED[path], "", text)
            if re.search(r"ui-(forge|builder|change)\b", path + text):
                found.append(path)
        self.assertEqual(found, [])
