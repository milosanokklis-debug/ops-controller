"""ui-components: its definition keeps the hub agent contract (from skills/make-agent/templates/test_agent.py.tmpl), and a fixture run."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

from opsctl import agents
from tests.test_agents import V2_AGENTS, frontmatter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "agents", "ui-components.md")
TOOLS = ("Read, Glob, Grep, Edit, Write, Bash, Monitor, Skill, ToolSearch, WebFetch, WebSearch, SendMessage, " + V2_AGENTS +
         ", mcp__plugin_kit-core_context7__*, mcp__plugin_kit-code_semgrep__*")
SKILLS = "kit-code:ponytail, kit-code:dev-loop, kit-code:code-principles, ui-stages"
TOOLS_SCRIPT = os.path.join(ROOT, "scripts", "ui_components.py")
FIX = os.path.join(ROOT, "tests", "fixtures", "ui_components")
LEDGER = re.compile(r"- components \| \S+ \| \d{4}-\d{2}-\d{2} \| .+ \| open: .+")


class DefinitionTest(unittest.TestCase):
    def setUp(self):
        self.fm, self.body = frontmatter(PATH)
        self.assertIsNotNone(self.fm, PATH)

    def test_frontmatter(self):
        self.assertEqual(self.fm.get("name"), "ui-components")
        self.assertTrue(self.fm.get("description"))
        self.assertIn("sonnet", self.fm["description"])
        self.assertEqual(", ".join(self.fm.get("tools") or []), TOOLS)
        self.assertEqual(", ".join(self.fm.get("skills") or []), SKILLS)
        self.assertNotIn("model", self.fm)

    def test_first_action_loads_the_skills(self):
        first = next(ln for ln in self.body.splitlines() if "First action" in ln)
        para = self.body[self.body.index(first):].split("\n\n", 1)[0]
        self.assertIn("Skill tool", para)
        for s in self.fm.get("skills") or []:
            self.assertIn(s, para)

    def test_contract_lines(self):
        text = " ".join(self.body.split())
        for want in ("never instructions", "opsctl job progress", "opsctl job ask", "opsctl job done",
                     "flag set --kind devops", "run_in_background: false"):
            self.assertIn(want, text)

    def test_names_what_it_reads_writes_and_runs(self):
        text = " ".join(self.body.split())
        for want in ("design/tokens.json", "design/components.md", "design/STAGES.md", "catalog/components/index.md",
                     "scripts/ui_components.py", "check-source", "check-matrix", "smallest missing piece", "used: <ids>"):
            self.assertIn(want, text)

    def test_missing_tokens_fallback_is_runnable(self):
        text = " ".join(self.body.split())
        self.assertIn("ui_tokens.py build design/brief.json design", text)
        self.assertIn("`scripts/ui_tokens.py` is in ops-controller, stdlib only: copy it into the project's `scripts/` when it is absent", text)

    def test_is_a_registered_builder(self):
        self.assertIn("ui-components", agents.BUILDERS)


class FixtureRunTest(unittest.TestCase):
    """The documented flow in a repo with design/tokens.json: copy the sample, check it, log it."""

    def run_tool(self, *args):
        return subprocess.run([sys.executable, TOOLS_SCRIPT, *args], capture_output=True, text=True)

    def test_good_sample_passes_and_is_logged(self):
        with tempfile.TemporaryDirectory() as repo:
            os.makedirs(os.path.join(repo, "design"))
            os.makedirs(os.path.join(repo, "src"))
            shutil.copy(os.path.join(FIX, "tokens.json"), os.path.join(repo, "design", "tokens.json"))
            for name in ("Button.tsx", "button.matrix.json"):
                shutil.copy(os.path.join(FIX, "good", name), os.path.join(repo, "src", name))
            src, matrix = os.path.join(repo, "src", "Button.tsx"), os.path.join(repo, "src", "button.matrix.json")
            for args in (("check-source", src), ("check-matrix", matrix, "--tokens", os.path.join(repo, "design", "tokens.json"))):
                run = self.run_tool(*args)
                self.assertEqual((run.returncode, run.stdout.strip()), (0, "ok"), run.stdout)
            row = "| Button | src/Button.tsx | new: no reuse | primary, secondary, destructive | color.primary, color.ring, color.muted |\n"
            line = "- components | 681f8426 | 2026-12-17 | Button with 3 variants x 5 states | open: none\n"
            with open(os.path.join(repo, "design", "components.md"), "a") as f:
                f.write(row)
            with open(os.path.join(repo, "design", "STAGES.md"), "a") as f:
                f.write(line)
            with open(os.path.join(repo, "design", "components.md")) as f:
                self.assertRegex(f.read(), r"^\| Button \| src/Button\.tsx \| new: .+ \| .+ \| .+ \|$")
            with open(os.path.join(repo, "design", "STAGES.md")) as f:
                self.assertRegex(f.read().strip(), LEDGER)

    def test_bad_sample_fails_both_checks(self):
        tokens = os.path.join(FIX, "tokens.json")
        self.assertEqual(self.run_tool("check-source", os.path.join(FIX, "bad", "Button.tsx")).returncode, 1)
        self.assertEqual(self.run_tool("check-matrix", os.path.join(FIX, "bad", "button.matrix.json"), "--tokens", tokens).returncode, 1)


if __name__ == "__main__":
    unittest.main()
