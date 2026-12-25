"""The method that turns the reference library into one written direction, and what each UI stage reads of it."""
import glob
import os
import re
import shlex
import unittest

from opsctl.uilib import cli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STAGES = os.path.join(ROOT, "skills", "ui-stages")
EXAMPLES = {"<kind>": "layouts", "<page type>": "homepage", "<style>": "bold", "<id>": "some-id", "<name>": "shop",
            "<ids>": "one two"}


def read(*parts):
    with open(os.path.join(*parts), encoding="utf-8") as f:
        return f.read()


class DirectionGuideTest(unittest.TestCase):
    def setUp(self):
        self.text = read(STAGES, "direction.md")
        self.flat = " ".join(self.text.split())

    def test_it_is_short(self):
        self.assertLessEqual(len(self.text.split()), 700)

    def test_every_command_parses_with_the_real_parser(self):
        commands = re.findall(r"`opsctl ui-lib ([^`]+)`", self.flat)
        for text in commands:
            for name, value in EXAMPLES.items():
                text = text.replace(name, value)
            try:
                cli.parser().parse_args(shlex.split(text))
            except SystemExit:
                self.fail("opsctl ui-lib %s does not parse" % text)
        self.assertLessEqual({"search", "show", "capture", "check-direction", "pick"}, {c.split()[0] for c in commands})
        self.assertIn("--use", self.flat)
        self.assertIn("--style", self.flat)

    def test_the_image_limit_and_order(self):
        for want in ("at most 8 images", "`desktop.webp`", "`phone.webp`"):
            self.assertIn(want, self.flat)

    def test_a_small_change_skips_it_and_only_the_chosen_one_is_noted(self):
        self.assertRegex(self.flat, r"(?i)skip.{0,80}small change")
        self.assertRegex(self.flat, r"only for the (chosen|picked) direction")

    def test_the_taste_rules_name_entries_that_exist(self):
        named = re.findall(r"`(catalog/qa/[^`]+\.md)`", self.text)
        self.assertGreaterEqual(len(named), 2)
        for pattern in named:
            self.assertTrue(glob.glob(os.path.join(STAGES, pattern)), pattern)

    def test_a_redesign_does_not_stop_at_the_old_direction(self):
        self.assertRegex(self.flat, r"`design/direction\.md` exists and no new look is asked")

    def test_it_says_which_pairs_need_contrast(self):
        self.assertIn("4.5:1", self.flat)


class OtherGuidesTest(unittest.TestCase):
    def test_the_options_come_from_the_library_without_figma(self):
        text = read(STAGES, "art-direction.md")
        self.assertLess(len(text.split()), 350)
        self.assertIn("(direction.md)", text)
        self.assertIn("two or three", text)
        self.assertIn("opsctl ui-lib pick", text)
        self.assertRegex(text, r"[Nn]o Figma")

    def test_the_ledger_lists_the_file_and_what_each_stage_reads(self):
        text = read(STAGES, "SKILL.md")
        self.assertIn("- `design/direction.md`", text)
        table = text[text.index("| Reads of the direction |"):].split("\n\n")[0] if "| Reads of the direction |" in text else ""
        want = {"ui-tokens": "colors", "ui-components": "components, motion", "ui-layout": "layout, navigation",
                "ui-state": "nothing", "ui-qa": "the whole file"}
        for agent, parts in want.items():
            self.assertRegex(table, r"(?m)^\| %s \| [^|\n]*%s" % (agent, parts))

    def test_the_site_list_still_points_to_the_library(self):
        text = read(ROOT, "plugins", "kit-design", "skills", "ui-references", "SKILL.md")
        self.assertIn("opsctl ui-lib search", text)
        self.assertIn("direction.md", text)


if __name__ == "__main__":
    unittest.main()
