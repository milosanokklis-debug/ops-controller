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
    "scripts/independent-review.sh", "skills/ui-stages/art-direction.md",
    "ops-pc-agents: src/slides/plan.ts", "ops-pc-agents: src/slides/review.ts",
] + ["skills/%s/SKILL.md" % n for n in ("agent-research", "make-agent", "ui-change", "ui-forge", "ui-stages")] + [
    "plugins/kit-code/skills/%s/SKILL.md" % n for n in
    ("caveman-report", "code-graph", "code-principles", "dev-loop", "ponytail", "ponytail-review")] + [
    "plugins/kit-core/skills/%s/SKILL.md" % n for n in ("build", "checkin", "find-skills", "supervise", "talkdown")] + [
    "plugins/kit-design/skills/%s/SKILL.md" % n for n in
    ("emil-design-eng", "emil-design-eng-digest", "shadcn", "ui-references")]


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


PATTERNS = ["Calibrate effort", "Keep research focused", "Ask for progress updates", "Reduce unnecessary check-ins",
            "Speed up slow commands", "Use the 1-hour cache for long commands", "Leave room for compaction summaries",
            "Ask for full detail in written work", "Make writing easier to follow", "Keep replies within a word limit",
            "Have the model work out calculations", "Keep quotes and code blocks under their bullets",
            "Ask for more polished visual work", "Ask for time estimates",
            "Open the system message with an introductory line", "Handle safeguard refusals",
            "Tell the model about a refusal"]


class DecisionsTest(unittest.TestCase):
    def test_every_guide_pattern_has_a_decision(self):
        rows = table("Guide patterns")
        self.assertEqual([r[0] for r in rows], PATTERNS)
        for name, decision, evidence, changed in rows:
            self.assertIn(decision, ("used", "not used"), name)
            self.assertTrue(evidence, name)
            if decision == "used":
                self.assertRegex(evidence, r"\b[0-9a-f]{8}\b", name)
                files = re.findall(r"`([^`]+)`", changed)
                self.assertTrue(files and all((ROOT / f).is_file() for f in files), name)

    def test_every_opus_role_has_an_effort_decision(self):
        rows = table("Effort")
        self.assertEqual(sorted(r[0] for r in rows), sorted(ALWAYS + BY_TIER + INHERIT + ["kit-code:verifier"]))
        for name, level, evidence, decision in rows:
            self.assertTrue(level and evidence and decision, name)


class ChecklistGuidanceTest(unittest.TestCase):
    def test_section_holds_links_read_date_and_evidence_rule(self):
        text = (ROOT / "docs/agent-checklist.md").read_text()
        self.assertIn("\n## Opus 5.6 guidance\n", text)
        section = text.split("\n## Opus 5.6 guidance\n", 1)[1].split("\n## ", 1)[0]
        for page in ("build-with-claude/prompt-engineering/prompting-claude-opus-5-6",
                     "models/opus-5-6/whats-new-opus-5-6", "models/opus-5-6/migration-guide",
                     "build-with-claude/prompt-engineering/claude-prompting-best-practices"):
            self.assertIn("https://platform.claude.com/docs/en/" + page, section)
        flat = " ".join(section.split())
        self.assertIn("read 2026-12-22", flat)
        self.assertRegex(flat, r"only for a problem seen in this setup's runs")
        self.assertRegex(flat, r"(?i)effort.*only with evidence")


class DryRunTest(unittest.TestCase):
    def test_changed_roles_have_before_and_after_runs(self):
        changed = {f for r in table("Guide patterns") for f in re.findall(r"`([^`]+)`", r[3]) if f.startswith("agents/")}
        runs = {}
        for role, side, *result in table("Dry runs"):
            self.assertEqual(len(result), 7, role)
            self.assertTrue(all(result), role)
            runs.setdefault(role, set()).add(side)
        for role in {"kit-code:verifier"} | changed:
            self.assertLessEqual({"before", "after"}, runs.get(role, set()), role)


if __name__ == "__main__":
    unittest.main()
