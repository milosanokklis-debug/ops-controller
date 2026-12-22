"""The Opus 5.6 prompting guidance (job f086d43c): the inventory, the report style, the decisions, the checklist."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs/audits/opus-5-6-prompts-2026-12-22.md"

ALWAYS = ["bigbosssteven", "qa-kevin", "project-manager", "project-planner", "lane-console", "project-console",
          "concierge-console"]
BY_TIER = ["builder", "ui-builder", "ui-forge", "local-builder", "agent-maker", "agent-researcher", "ui-tokens",
           "ui-components", "ui-layout", "ui-state", "ui-qa", "qualifier", "project-qualifier", "agent-audit",
           "hub-audit", "agent-improver", "hub-improver"]
INHERIT = ["ui-forge-director", "ui-forge-assets", "ui-forge-builder", "ui-forge-critic", "ui-forge-fx"]
PROMPTS = ["agents/%s.md" % n for n in ALWAYS + BY_TIER + INHERIT] + [
    "agents/shared/hub-builder.md", "agents-src/qualifier.md.tmpl", "skills/make-agent/templates/agent.md.tmpl",
    "plugins/kit-code/agents/verifier.md", "opsctl/agents.py", "opsctl/audit.py", "opsctl/console.py",
    "ops-pc-agents: src/slides/plan.ts", "ops-pc-agents: src/slides/review.ts",
] + ["skills/%s/SKILL.md" % n for n in ("agent-research", "make-agent", "ui-change", "ui-forge", "ui-stages")] + [
    "plugins/kit-code/skills/%s/SKILL.md" % n for n in
    ("caveman-report", "code-graph", "code-principles", "dev-loop", "ponytail", "ponytail-review")] + [
    "plugins/kit-core/skills/%s/SKILL.md" % n for n in ("build", "checkin", "find-skills", "supervise", "talkdown")]


def table(heading):
    """The data rows of the first table under `## heading`, each a list of cells."""
    parts = DOC.read_text().split("\n## %s\n" % heading, 1) if DOC.is_file() else []
    if len(parts) != 2:
        return []
    rows = [l for l in parts[1].split("\n## ", 1)[0].splitlines() if l.startswith("|")]
    return [[c.strip() for c in l.strip("|").split("|")] for l in rows[2:]]


class InventoryTest(unittest.TestCase):
    def test_one_row_per_prompt_with_a_conflict_cell(self):
        rows = table("Inventory")
        self.assertEqual(sorted(r[0].strip("`") for r in rows), sorted(PROMPTS))
        for name, runs, conflict in rows:
            self.assertTrue(runs, name)
            self.assertRegex(conflict, r"^none\b|`[^`]+:\d+", name)


class ReportStyleTest(unittest.TestCase):
    TEXT = (ROOT / "plugins/kit-code/skills/caveman-report/SKILL.md").read_text()

    def test_no_rule_drops_grammar(self):
        self.assertNotRegex(self.TEXT, r"(?i)drop (articles|grammar)")
        self.assertNotIn("[thing]", self.TEXT)
        self.assertRegex(self.TEXT, r"(?i)complete sentences")

    def test_the_contract_stays(self):
        flat = " ".join(self.TEXT.split())
        for kept in ("name: caveman-report", "Answer first", "Payload verbatim", "STATUS, CHANGED, VERIFIED, FINDINGS, OPEN",
                     "their order never change", "security warning", "irreversible action", "JuliusBrussee/caveman",
                     "Apache-2.0", "NOTICE"):
            self.assertIn(kept, flat)


if __name__ == "__main__":
    unittest.main()
