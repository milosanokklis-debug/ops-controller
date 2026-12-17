"""ui_qa.py: static page checks against planted faults, and the qa-report checker."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "scripts", "ui_qa.py")
FIX = os.path.join(ROOT, "tests", "fixtures", "ui_qa")
RULES = ("html-lang", "img-alt", "input-label", "button-name", "link-name", "heading-order", "duplicate-id",
         "tabindex-positive", "viewport-zoom", "focus-outline-removed", "reduced-motion", "target-size", "contrast",
         "hard-coded-value")


def run(*args):
    return subprocess.run([sys.executable, TOOL, *args], capture_output=True, text=True)


class CheckPageTest(unittest.TestCase):
    def test_faulty_page_trips_every_rule(self):
        p = run("check-page", os.path.join(FIX, "faulty", "index.html"), os.path.join(FIX, "faulty", "style.css"))
        self.assertEqual(p.returncode, 1, p.stdout)
        for rule in RULES:
            self.assertRegex(p.stdout, r"(?m)^\S+:\d+: %s: " % rule, "%s\n%s" % (rule, p.stdout))

    def test_fixed_page_is_ok(self):
        p = run("check-page", os.path.join(FIX, "fixed", "index.html"), os.path.join(FIX, "fixed", "style.css"),
                "--tokens", os.path.join(FIX, "fixed", "tokens.css"))
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "ok"), p.stdout)

    def test_unreadable_file_fails(self):
        p = run("check-page", os.path.join(FIX, "missing.html"))
        self.assertEqual(p.returncode, 1)
        self.assertIn("cannot read", p.stdout)

    def test_rules_are_exposed(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import ui_qa
        self.assertEqual(sorted(ui_qa.RULES), sorted(RULES))


class CheckReportTest(unittest.TestCase):
    def test_bad_report_prints_each_problem(self):
        p = run("check-report", os.path.join(FIX, "report-bad.md"))
        self.assertEqual(p.returncode, 1)
        self.assertIn("missing stage", p.stdout)
        self.assertIn("PASS with an open finding", p.stdout)
        self.assertIn("390", p.stdout)

    def test_good_report_is_ok(self):
        p = run("check-report", os.path.join(FIX, "report-good.md"))
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "ok"), p.stdout)

    def test_usage_error(self):
        self.assertEqual(run().returncode, 2)


if __name__ == "__main__":
    unittest.main()
