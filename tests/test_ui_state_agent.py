"""ui-state: its definition keeps the hub agent contract (from skills/make-agent/templates/test_agent.py.tmpl), a fixture run and the fixture screen."""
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
PATH = os.path.join(ROOT, "agents", "ui-state.md")
TOOLS = ("Read, Glob, Grep, Edit, Write, Bash, Monitor, Skill, ToolSearch, WebFetch, WebSearch, SendMessage, " + V2_AGENTS +
         ", mcp__plugin_kit-core_context7__*, mcp__plugin_kit-code_semgrep__*")
SKILLS = "kit-code:ponytail, kit-code:dev-loop, kit-code:code-principles, ui-stages"
TOOLS_SCRIPT = os.path.join(ROOT, "scripts", "ui_state.py")
FIX = os.path.join(ROOT, "tests", "fixtures", "ui_state")
LEDGER = re.compile(r"- state \| \S+ \| \d{4}-\d{2}-\d{2} \| .+ \| open: .+")


class DefinitionTest(unittest.TestCase):
    def setUp(self):
        self.fm, self.body = frontmatter(PATH)
        self.assertIsNotNone(self.fm, PATH)

    def test_frontmatter(self):
        self.assertEqual(self.fm.get("name"), "ui-state")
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
        for want in ("design/tokens.json", "design/components.md", "design/routes.md", "design/data.md",
                     "design/STAGES.md", "catalog/state/index.md", "scripts/ui_state.py", "check-data",
                     "check-source", "smallest missing piece", "used: <ids>", "never ask the owner",
                     "sonnet", "opus"):
            self.assertIn(want, text)

    def test_is_a_registered_builder(self):
        self.assertIn("ui-state", agents.BUILDERS)


class FixtureRunTest(unittest.TestCase):
    """The documented flow: check the data table, log the run."""

    def run_tool(self, *args):
        return subprocess.run([sys.executable, TOOLS_SCRIPT, *args], capture_output=True, text=True)

    def test_good_data_passes_and_is_logged(self):
        with tempfile.TemporaryDirectory() as repo:
            os.makedirs(os.path.join(repo, "design"))
            shutil.copy(os.path.join(FIX, "good", "data.md"), os.path.join(repo, "design", "data.md"))
            run = self.run_tool("check-data", os.path.join(repo, "design", "data.md"))
            self.assertEqual((run.returncode, run.stdout.strip()), (0, "ok"), run.stdout)
            line = "- state | dea9d869 | 2026-12-17 | data for 3 screens, used: tanstack-query-polling | open: none\n"
            with open(os.path.join(repo, "design", "STAGES.md"), "a") as f:
                f.write(line)
            with open(os.path.join(repo, "design", "STAGES.md")) as f:
                self.assertRegex(f.read().strip(), LEDGER)

    def test_bad_data_fails(self):
        self.assertEqual(self.run_tool("check-data", os.path.join(FIX, "bad", "data.md")).returncode, 1)


class FixtureScreenTest(unittest.TestCase):
    screen = os.path.join(FIX, "screen")

    def read(self, name):
        with open(os.path.join(self.screen, name), encoding="utf-8") as f:
            return f.read()

    def test_screen_uses_tokens_only(self):
        tool = os.path.join(ROOT, "scripts", "ui_components.py")
        p = subprocess.run([sys.executable, tool, "check-source", os.path.join(self.screen, "screen.css"),
                            os.path.join(self.screen, "index.html")], capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "ok"), p.stdout)

    def test_screen_shows_all_four_states(self):
        html = self.read("index.html")
        for want in ('data-state="loading"', 'data-state="empty"', 'data-state="error"', 'data-state="success"',
                     'aria-busy="true"', 'role="status"', 'role="alert"'):
            self.assertIn(want, html)

    def test_screenshots_exist_at_both_widths(self):
        for name in ("screen-1440.png", "screen-390.png"):
            self.assertGreater(os.path.getsize(os.path.join(FIX, "screens", name)), 5 * 1024, name)


if __name__ == "__main__":
    unittest.main()
