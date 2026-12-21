import re
import unittest
from pathlib import Path

PLAN = Path(__file__).resolve().parent.parent / "docs/plans/stronger-automation.md"


def section(text, name):
    m = re.search(rf"^## {name}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    assert m, f"missing section ## {name}"
    return m.group(1)


class StrongerAutomationPlan(unittest.TestCase):
    def setUp(self):
        self.text = PLAN.read_text()

    def test_sections(self):
        for name in ("Findings", "Follow-ups", "Sequencing"):
            section(self.text, name)

    def test_nine_findings_with_evidence(self):
        body = section(self.text, "Findings")
        items = re.split(r"^(?=\d+\. )", body, flags=re.M)[1:]
        self.assertEqual([i.split(".")[0] for i in items], [str(n) for n in range(1, 10)])
        for i in items:
            self.assertIn("Evidence:", i)

    def test_follow_ups(self):
        body = section(self.text, "Follow-ups")
        items = re.split(r"^(?=### F\d)", body, flags=re.M)[1:]
        self.assertEqual(sorted(i[5] for i in items), list("01234567"))
        for i in items:
            for key in ("Repos:", "Agent:", "Mode:", "Size:", "Prompt:"):
                self.assertIn(key, i, f"{i[:6]} lacks {key}")


if __name__ == "__main__":
    unittest.main()
