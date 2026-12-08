"""Shape of the agent-audit report for the 31 targets the 2026-12-07 cycle did not reach."""
import re
import unittest
from pathlib import Path

REPORT = Path(__file__).resolve().parent.parent / "docs/audits/agent-audit-2026-12-07-rest.md"

TARGETS = [
    "agents/project-qualifier.md", "agents/project-scribe.md", "agents/qa-kevin.md", "agents/qualifier.md",
    "agents/ui-builder.md", "agents/ui-forge-assets.md", "agents/ui-forge-builder.md", "agents/ui-forge-critic.md",
    "agents/ui-forge-director.md", "agents/ui-forge-fx.md", "agents/ui-forge.md",
    "plugins/kit-code", "plugins/kit-code/skills/caveman-report", "plugins/kit-code/skills/code-graph",
    "plugins/kit-code/skills/code-principles", "plugins/kit-code/skills/dev-loop", "plugins/kit-code/skills/ponytail",
    "plugins/kit-code/skills/ponytail-review",
    "plugins/kit-core", "plugins/kit-core/skills/build", "plugins/kit-core/skills/checkin",
    "plugins/kit-core/skills/find-skills", "plugins/kit-core/skills/supervise", "plugins/kit-core/skills/talkdown",
    "plugins/kit-design", "plugins/kit-design/skills/emil-design-eng", "plugins/kit-design/skills/shadcn",
    "plugins/kit-design/skills/ui-references", "plugins/kit-stack", "skills/ui-change", "skills/ui-forge",
]
DONE = ["Explore", "agent-audit", "bigbosssteven", "builder", "devops", "hub-audit", "lane-console-events",
        "lane-console", "local-builder", "project-planner"]

LINE = re.compile(r"^- `([^`]+)`: (\S+) — (.+)$")


def outcome_lines():
    text = REPORT.read_text()
    section = text.split("## Outcomes", 1)[1].split("\n## ", 1)[0]
    return [LINE.match(l) for l in section.splitlines() if l.startswith("- `")]


class ReportShape(unittest.TestCase):
    def test_one_line_per_target(self):
        names = [m.group(1) for m in outcome_lines() if m]
        self.assertEqual(sorted(names), sorted(TARGETS))
        self.assertEqual(len(outcome_lines()), 31)

    def test_no_done_target(self):
        for m in outcome_lines():
            self.assertNotIn(m.group(1).rsplit("/", 1)[-1].removesuffix(".md"), DONE)

    def test_outcome_words_and_fields(self):
        for m in outcome_lines():
            target, outcome, rest = m.groups()
            with self.subTest(target=target):
                self.assertIn(outcome, ("nothing", "fixed", "follow-up"))
                if outcome in ("fixed", "follow-up"):
                    self.assertIn("metric:", rest)
                    self.assertIn("baseline:", rest)
                if outcome == "fixed":
                    self.assertIn("after:", rest)
                if outcome == "follow-up":
                    self.assertIn("why:", rest)

    def test_follow_up_section(self):
        text = REPORT.read_text()
        self.assertIn("## Proposed follow-up jobs", text)
        tail = text.split("## Proposed follow-up jobs", 1)[1]
        for field in ("Target:", "Why:", "Size:", "Mode:"):
            self.assertIn(field, tail)


if __name__ == "__main__":
    unittest.main()
