import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent / "plugins/kit-code/skills/ponytail-review"


class PonytailReviewSplit(unittest.TestCase):
    def test_skill_points_to_output_format(self):
        text = (SKILL / "SKILL.md").read_text()
        self.assertLess(len(text.splitlines()), 80)
        self.assertNotIn("If we skip it", text)
        self.assertIn("output-format.md", text)

    def test_output_format_holds_user_format(self):
        text = (SKILL / "output-format.md").read_text()
        self.assertIn("If we skip it", text)
        self.assertIn("Verdict:", text)


if __name__ == "__main__":
    unittest.main()
