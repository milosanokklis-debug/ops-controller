"""opsctl ui-lib check-direction: a written direction names real entries from different sites that nobody used lately."""
import datetime
import json
import os
import re
import tempfile
import unittest

from tests import ui_library_fakes as fakes
from tests.ui_library_fakes import entry

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUIDE = os.path.join(ROOT, "skills", "ui-stages", "direction.md")
GOOD = """# Direction

Brief: a stock page for warehouse staff who scan it standing up
Page type: dashboard
Signature: the shelf code is the biggest thing on the screen
Search cost: 9000 tokens (5 searches, 6 images)

| part | id | take | why |
|---|---|---|---|
| layout | layout-a | a 2/3 table and a 1/3 detail pane | staff compare rows, then act on one |
| navigation | `nav-a` | five tabs at the bottom | one thumb, gloves on |
| colors | color-a | the light scheme, the accent only on alerts | read under bright lamps |
| components | lib-a | table and dialog | keyboard and scanner input work |
| motion | none | | staff want no waiting |
"""


class CheckDirectionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "direction.md")
        self.pc = fakes.Pc(tmp.name, fakes.one_of_each() + [
            entry("libraries", "b"), entry("navigation", "same", url="https://www.layout-a.example.com/menu")])

    def check(self, text=GOOD, project="stock"):
        with open(self.path, "w") as f:
            f.write(text)
        rc, out, err = self.pc.run("check-direction", self.path, "--project", project)
        self.assertEqual(err, "")
        return rc, out.splitlines()

    def refused(self, old, new, *words):
        self.assertIn(old, GOOD)
        rc, lines = self.check(GOOD.replace(old, new))
        self.assertEqual((rc, len(lines)), (1, 1), lines)
        for word in words:
            self.assertIn(word, lines[0])

    def picked(self, project, days_ago, *ids):
        on = (datetime.date.today() - datetime.timedelta(days=days_ago)).isoformat()
        os.makedirs(self.pc.private, exist_ok=True)
        with open(os.path.join(self.pc.private, "recent.json"), "w") as f:
            json.dump({"picked": [{"id": i, "project": project, "on": on} for i in ids]}, f)

    def test_a_good_direction_is_ok(self):
        self.assertEqual(self.check(), (0, ["ok"]))

    def test_a_missing_or_empty_line_is_named(self):
        for name in ("Brief", "Page type", "Signature", "Search cost"):
            line = re.search(r"(?m)^%s: .*\n" % name, GOOD).group()
            self.refused(line, "", name)
            self.refused(line, name + ":\n", name)

    def test_an_unknown_page_type_is_refused(self):
        self.refused("Page type: dashboard", "Page type: cockpit", "Page type", "cockpit", "homepage")

    def test_a_missing_part_is_named(self):
        for part in ("layout", "navigation", "colors", "components", "motion"):
            self.refused(re.search(r"(?m)^\| %s .*\n" % part, GOOD).group(), "", part)

    def test_an_unknown_or_wrong_kind_of_id_is_refused(self):
        self.refused("layout-a", "layout-zz", "layout", "layout-zz", "no such entry")
        self.refused("lib-a", "anim-a", "components", "anim-a", "libraries")
        self.refused("color-a", "none", "colors", "none")

    def test_an_empty_take_or_why_is_refused(self):
        self.refused("table and dialog", " ", "components", "take")
        self.refused("one thumb, gloves on", " ", "navigation", "why")
        self.refused("staff want no waiting", " ", "motion", "why")

    def test_a_broken_row_is_refused(self):
        self.refused("table and dialog", "table | dialog", "components", "4 cells")
        self.refused("| motion |", "| sound | none | | quiet |\n| motion |", "sound")
        self.refused("| navigation |", "| layout | layout-a | a | b |\n| navigation |", "layout", "one row")

    def test_layout_navigation_and_colors_come_from_three_hosts(self):
        self.refused("nav-a", "nav-same", "layout", "navigation", "layout-a.example.com")

    def test_components_may_take_from_two_libraries(self):
        self.assertEqual(self.check(GOOD.replace("| motion |", "| components | lib-b | charts | fast |\n| motion |")), (0, ["ok"]))

    def test_another_projects_recent_pick_is_refused(self):
        self.picked("shop", 89, "nav-a", "lib-a")
        rc, lines = self.check()
        self.assertEqual((rc, len(lines)), (1, 1), lines)
        for word in ("navigation", "nav-a", "shop"):
            self.assertIn(word, lines[0])

    def test_an_old_pick_and_the_projects_own_picks_are_fine(self):
        self.picked("shop", 91, "layout-a", "nav-a", "color-a")
        self.assertEqual(self.check(), (0, ["ok"]))
        self.picked("Stock", 1, "layout-a", "nav-a", "color-a")
        self.assertEqual(self.check(), (0, ["ok"]))

    def test_every_problem_is_printed(self):
        rc, lines = self.check("nothing here\n")
        self.assertEqual((rc, len(lines)), (1, 9), lines)

    def test_a_missing_file_or_bad_project_is_a_usage_error(self):
        rc, _, err = self.pc.run("check-direction", self.path, "--project", "stock")
        self.assertEqual(rc, 2)
        self.assertIn(self.path, err)
        self.check()
        self.assertEqual(self.pc.run("check-direction", self.path, "--project", "a\nb")[0], 2)

    def test_the_format_in_the_guide_passes_when_filled_in(self):
        with open(GUIDE, encoding="utf-8") as f:
            text = re.search(r"(?s)```markdown\n(.*?)```", f.read()).group(1)
        for kind, name in (("layout", "layout-a"), ("navigation", "nav-a"), ("colors", "color-a"),
                           ("components", "lib-a"), ("motion", "anim-a")):
            text = text.replace("| %s | <id>" % kind, "| %s | %s" % (kind, name))
        self.assertEqual(self.check(text.replace("<page type>", "homepage")), (0, ["ok"]))


if __name__ == "__main__":
    unittest.main()
