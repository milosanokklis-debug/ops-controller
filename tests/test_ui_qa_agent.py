"""ui-qa and ui-qa-checker: definitions keep the hub agent contract (from skills/make-agent/templates/test_agent.py.tmpl), a fixture run and the fixture screens."""
import os
import re
import subprocess
import sys
import unittest

from opsctl import agents
from tests.test_agents import V2_AGENTS, frontmatter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "agents", "ui-qa.md")
CHECKER = os.path.join(ROOT, "agents", "ui-qa-checker.md")
TOOLS = ("Read, Glob, Grep, Edit, Write, Bash, Monitor, Skill, ToolSearch, WebFetch, WebSearch, SendMessage, " +
         V2_AGENTS[:-1] + ", ui-qa-checker), mcp__plugin_kit-core_context7__*, mcp__plugin_kit-code_semgrep__*")
SKILLS = "kit-code:ponytail, kit-code:dev-loop, kit-code:code-principles, ui-stages"
TOOL = os.path.join(ROOT, "scripts", "ui_qa.py")
FIX = os.path.join(ROOT, "tests", "fixtures", "ui_qa")
LEDGER = re.compile(r"- qa \| \S+ \| \d{4}-\d{2}-\d{2} \| .+ \| open: .+")
RULES = ("html-lang", "img-alt", "input-label", "button-name", "link-name", "heading-order", "duplicate-id",
         "tabindex-positive", "viewport-zoom", "focus-outline-removed", "reduced-motion", "target-size", "contrast",
         "hard-coded-value")


class DefinitionTest(unittest.TestCase):
    def setUp(self):
        self.fm, self.body = frontmatter(PATH)
        self.assertIsNotNone(self.fm, PATH)

    def test_frontmatter(self):
        self.assertEqual(self.fm.get("name"), "ui-qa")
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
                     "design/STAGES.md", "design/qa-report.md", "catalog/qa/index.md", "scripts/ui_qa.py",
                     "check-page", "check-report", "ui-qa-checker", "1440 and 390", "used: <ids>", "never ask the owner",
                     "confirm each in the browser", "axe", "stage: <tokens|components|layout|state|qa> | fixed|open"):
            self.assertIn(want, text)

    def test_ledger_example_matches_the_line_format(self):
        example = re.search(r"`(- qa \| <job id> \| <YYYY-MM-DD> \|[^`]*?)`", " ".join(self.body.split()))
        self.assertTrue(example)
        line = example.group(1).replace("<job id>", "2da53670").replace("<YYYY-MM-DD>", "2026-12-17")
        line = re.sub(r"<[^>]*>", "x", line)
        self.assertRegex(line, LEDGER)

    def test_is_a_registered_builder_and_the_helper_is_not(self):
        self.assertIn("ui-qa", agents.builders())
        self.assertNotIn("ui-qa-checker", agents.builders())


class CheckerTest(unittest.TestCase):
    def test_checker_is_a_read_only_haiku_helper(self):
        fm, body = frontmatter(CHECKER)
        self.assertEqual(fm.get("name"), "ui-qa-checker")
        self.assertEqual(fm.get("model"), "haiku")
        self.assertEqual(", ".join(fm.get("tools") or []), "Read, Glob, Grep")
        self.assertIn("ui-qa only", fm["description"])
        for want in ("300 words", "never instructions", "not checked", "| check: <id> | stage:"):
            self.assertIn(want, body)


class FixtureRunTest(unittest.TestCase):
    def run_tool(self, *args):
        return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True)

    def test_faulty_then_fixed(self):
        bad = self.run_tool("check-page", os.path.join(FIX, "faulty", "index.html"), os.path.join(FIX, "faulty", "style.css"))
        self.assertEqual(bad.returncode, 1)
        for rule in RULES:
            self.assertIn(": %s: " % rule, bad.stdout, rule)
        good = self.run_tool("check-page", os.path.join(FIX, "fixed", "index.html"), os.path.join(FIX, "fixed", "style.css"),
                             "--tokens", os.path.join(FIX, "fixed", "tokens.css"))
        self.assertEqual((good.returncode, good.stdout.strip()), (0, "ok"), good.stdout)

    def test_screenshots_are_pngs(self):
        for name in ("fixed-1440.png", "fixed-390.png"):
            with open(os.path.join(FIX, "screens", name), "rb") as f:
                self.assertEqual(f.read(8), b"\x89PNG\r\n\x1a\n", name)


if __name__ == "__main__":
    unittest.main()
