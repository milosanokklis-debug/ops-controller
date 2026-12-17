"""The qa catalog: the validator accepts it, it is large and varied, and every ui_qa.py rule is named in a Check."""
import os
import re
import sys
import unittest
from urllib.parse import urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(ROOT, "skills", "ui-stages", "catalog", "qa")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import check_ui_catalog  # noqa: E402
import ui_qa  # noqa: E402


def entries():
    for name in sorted(os.listdir(FOLDER)):
        if name.endswith(".md") and name != "index.md":
            with open(os.path.join(FOLDER, name), encoding="utf-8") as f:
                yield name, f.read()


class QaCatalogTest(unittest.TestCase):
    def test_validator_has_no_qa_problems(self):
        root = os.path.dirname(FOLDER)
        self.assertEqual(check_ui_catalog.validate(root, check_ui_catalog.MINIMUMS), [])
        self.assertGreaterEqual(check_ui_catalog.MINIMUMS["qa"], 40)

    def test_at_least_40_entries_from_8_hosts(self):
        found = list(entries())
        self.assertGreaterEqual(len(found), 40)
        hosts = {urlparse(re.search(r"\nsource: (\S+)\n", t).group(1)).netloc for _, t in found}
        self.assertGreaterEqual(len(hosts), 8, hosts)

    def test_every_rule_is_named_in_a_check_section(self):
        checks = " ".join(re.search(r"## Check\n(.*)", t, re.S).group(1) for _, t in entries())
        for rule in ui_qa.RULES:
            self.assertIn(rule, checks, rule)

    def test_license_rule(self):
        for name, text in entries():
            if "\nlicense: MPL-2.0\n" in text or "\nlicense: W3C" in text:
                self.assertIn("\ncopied: false\n", text, name)

    def test_names_new_wcag_22_criteria_and_apg_patterns(self):
        ids = [n[:-3] for n, _ in entries()]
        for want in ("2-4-11", "2-5-7", "2-5-8", "3-3-7", "3-3-8", "dialog", "menu-button", "tabs", "combobox",
                     "disclosure", "listbox", "lcp", "inp", "cls", "reduced-motion", "anti-slop", "rubric"):
            self.assertTrue(any(want in i for i in ids), want)


if __name__ == "__main__":
    unittest.main()
