"""Shape of the F8 live cost report and its link from the audit's F8 entry."""
import re
import unittest
from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs/audits"
REPORT = DOCS / "agent-cost-2026-12-08.md"
AUDIT = DOCS / "agent-audit-2026-12-07-rest.md"
AGENTS = ["ui-builder", "ui-forge", "qa-kevin", "qualifier"]
ROW = re.compile(r"^\| (\S+) \| (\S+) \| (\d+) \| ([\d.]+) \| ([\d.]+) \| ([\d.]+):1 \|$")


class CostReportShape(unittest.TestCase):
    def test_table_has_a_row_per_agent(self):
        rows = [m for m in map(ROW.match, REPORT.read_text().splitlines()) if m]
        self.assertEqual(sorted({m.group(1) for m in rows}), sorted(AGENTS))

    def test_ui_builder_before_after(self):
        text = REPORT.read_text()
        self.assertIn("## ui-builder before/after", text)
        section = text.split("## ui-builder before/after", 1)[1].split("\n## ", 1)[0]
        self.assertIn("before", section.lower())
        self.assertIn("after", section.lower())
        self.assertRegex(section, r"(?i)\bn\s*=\s*\d+")

    def test_f8_links_report(self):
        f8 = AUDIT.read_text().split("**F8:", 1)[1].split("- **F9:", 1)[0]
        self.assertIn("Done: see agent-cost-2026-12-08.md", f8)


if __name__ == "__main__":
    unittest.main()
