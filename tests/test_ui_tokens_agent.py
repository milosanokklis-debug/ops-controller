"""ui-tokens: its definition keeps the hub agent contract (from skills/make-agent/templates/test_agent.py.tmpl), and a fixture run."""
import json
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
PATH = os.path.join(ROOT, "agents", "ui-tokens.md")
TOOLS = ("Read, Glob, Grep, Edit, Write, Bash, Monitor, Skill, ToolSearch, WebFetch, WebSearch, SendMessage, " + V2_AGENTS +
         ", mcp__plugin_kit-core_context7__*, mcp__plugin_kit-code_semgrep__*")
SKILLS = "kit-code:ponytail, kit-code:dev-loop, kit-code:code-principles, ui-stages"
TOOLS_SCRIPT = os.path.join(ROOT, "scripts", "ui_tokens.py")
BRIEF = os.path.join(ROOT, "tests", "fixtures", "ui_tokens", "brief.json")
LEDGER = re.compile(r"- tokens \| \S+ \| \d{4}-\d{2}-\d{2} \| .+ \| open: .+")


class DefinitionTest(unittest.TestCase):
    def setUp(self):
        self.fm, self.body = frontmatter(PATH)
        self.assertIsNotNone(self.fm, PATH)

    def test_frontmatter(self):
        self.assertEqual(self.fm.get("name"), "ui-tokens")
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
        for want in ("design/tokens.json", "design/STAGES.md", "scripts/ui_tokens.py", "catalog/tokens/index.md",
                     "smallest missing piece", "used: <ids>", "ui_tokens.py build", "ui_tokens.py check"):
            self.assertIn(want, text)

    def test_a_direction_sets_the_palette_and_fonts(self):
        line = next(ln for ln in " ".join(self.body.split()).split(" - ") if "`palette`" in ln)
        for want in ("design/direction.md", "`fonts`", "opsctl ui-lib show"):
            self.assertIn(want, line)

    def test_is_a_registered_builder(self):
        self.assertIn("ui-tokens", agents.BUILDERS)


class FixtureRunTest(unittest.TestCase):
    """The documented commands on the sample brief, in a repo with an empty design/."""

    def run_tool(self, *args):
        return subprocess.run([sys.executable, TOOLS_SCRIPT, *args], capture_output=True, text=True)

    def test_brief_becomes_accepted_tokens_and_a_ledger_line(self):
        with tempfile.TemporaryDirectory() as repo:
            design = os.path.join(repo, "design")
            os.makedirs(design)
            shutil.copy(BRIEF, os.path.join(design, "brief.json"))
            built = self.run_tool("build", os.path.join(design, "brief.json"), design)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)
            checked = self.run_tool("check", os.path.join(design, "tokens.json"))
            self.assertEqual((checked.returncode, checked.stdout.strip()), (0, "ok"))
            with open(os.path.join(design, "STAGES.md"), "a") as f:
                f.write("- tokens | f19f979a | 2026-12-17 | tokens.json and tokens.css from the brief | open: none\n")
            with open(os.path.join(design, "STAGES.md")) as f:
                self.assertRegex(f.read().strip(), LEDGER)
            with open(os.path.join(design, "tokens.json")) as f:
                self.assertIn("palette", json.load(f))
            self.assertTrue(os.path.isfile(os.path.join(design, "tokens.css")))


if __name__ == "__main__":
    unittest.main()
