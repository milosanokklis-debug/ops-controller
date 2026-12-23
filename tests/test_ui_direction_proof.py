"""The proof of the direction method: two briefs, built with and without the library, with every number shown."""
import re
import unittest
from pathlib import Path

PROOF = Path(__file__).resolve().parent.parent / "docs" / "ui-direction-proof"
BRIEFS = ("Saltmarsh Ferries", "Hollin & Daughters")
RUBRIC = ("Fits the brief", "Distinct identity", "Hierarchy and type", "Color", "Navigation at both sizes",
          "Free of generic AI tells")
MAX_BYTES = 300_000


class DirectionProofTest(unittest.TestCase):
    def setUp(self):
        self.text = (PROOF / "README.md").read_text(encoding="utf-8")

    def rows(self, first_cell):
        """The other cells of every table row that starts with first_cell."""
        lines = re.findall(r"(?m)^\| *%s *\|(.+)\|$" % re.escape(first_cell), self.text)
        return [[cell.strip() for cell in line.split("|")] for line in lines]

    def test_it_names_both_briefs(self):
        briefs = (PROOF / "briefs.md").read_text(encoding="utf-8")
        for name in BRIEFS:
            self.assertIn(name, self.text)
            self.assertIn(name, briefs)

    def test_it_links_eight_small_images(self):
        links = set(re.findall(r"\]\(([^)]+\.webp)\)", self.text))
        self.assertEqual(len(links), 8)
        self.assertEqual(links, {path.name for path in PROOF.glob("*.webp")})
        for link in links:
            self.assertLessEqual((PROOF / link).stat().st_size, MAX_BYTES, link)

    def test_every_rubric_line_has_a_score_for_every_page(self):
        for line in RUBRIC:
            rows = self.rows(line)
            self.assertTrue(rows, line)
            for scores in rows:
                self.assertEqual(len(scores), 4, line)
                for score in scores:
                    self.assertRegex(score, r"^[1-5]$", line)

    def test_the_totals_add_up(self):
        lines = [self.rows(line) for line in RUBRIC]
        for number, totals in enumerate(self.rows("Total")):
            for page, total in enumerate(totals):
                self.assertEqual(int(total), sum(int(rows[number][page]) for rows in lines))

    def test_each_direction_has_its_token_cost(self):
        for brief in ("dashboard", "homepage"):
            costs = [row for row in self.rows("All steps, %s" % brief)]
            self.assertTrue(costs, brief)
            for text, images, total in costs:
                number = [int(cell.replace(",", "")) for cell in (text, images, total)]
                self.assertEqual(number[0] + number[1], number[2])

    def test_it_says_that_the_sample_is_small(self):
        self.assertIn("small sample", self.text)


if __name__ == "__main__":
    unittest.main()
