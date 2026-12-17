"""ui_qa.py: static page checks against planted faults, and the qa-report checker."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "scripts", "ui_qa.py")
FIX = os.path.join(ROOT, "tests", "fixtures", "ui_qa")
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import ui_qa

RULES = ui_qa.RULES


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

    def page(self, html, css=""):
        with tempfile.TemporaryDirectory() as d:
            h, c = os.path.join(d, "i.html"), os.path.join(d, "s.css")
            for path, text in ((h, html), (c, css)):
                with open(path, "w") as f:
                    f.write(text)
            return run("check-page", h, c).stdout

    def test_comments_do_not_hide_faults(self):
        out = self.page("<html lang=en>", "/* :focus-visible prefers-reduced-motion */\na { outline: none; transition: color 1s; }")
        self.assertIn("focus-outline-removed", out)
        self.assertIn("reduced-motion", out)

    def test_focus_visible_rule_that_removes_the_outline_does_not_count(self):
        self.assertIn("focus-outline-removed", self.page("<html lang=en>", ":focus-visible { outline: none; }"))

    def test_inline_style_block_is_checked(self):
        out = self.page("<html lang=en><style>\na { outline: none; }\n</style>")
        self.assertRegex(out, r"i\.html:2: focus-outline-removed")

    def test_type_and_viewport_are_case_insensitive(self):
        out = self.page('<html lang=en><meta name=viewport content="User-Scalable=No"><INPUT TYPE=HIDDEN>')
        self.assertIn("viewport-zoom", out)
        self.assertNotIn("input-label", out)


class CheckReportTest(unittest.TestCase):
    def test_bad_report_prints_each_problem(self):
        p = run("check-report", os.path.join(FIX, "report-bad.md"))
        self.assertEqual(p.returncode, 1)
        self.assertIn("missing stage", p.stdout)
        self.assertIn("PASS with an open finding", p.stdout)
        self.assertIn("390", p.stdout)

    def report(self, text):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "r.md")
            with open(path, "w") as f:
                f.write(text)
            return run("check-report", path)

    def test_finding_without_file_and_line_is_a_problem(self):
        p = self.report("PASS\n- badline | check: x | open\nscreens: 1440 and 390\nchecks: x\n")
        self.assertEqual(p.returncode, 1)
        self.assertIn("line 2", p.stdout)

    def test_unknown_stage_is_a_problem(self):
        p = self.report("FAIL\n- a.css:1 - x | check: x | stage: ui | open\nscreens: 1440 and 390\nchecks: x\n")
        self.assertIn("not one of", p.stdout)

    def test_pass_with_an_open_finding_alone(self):
        p = self.report("PASS\n- a.css:1 - x | check: x | stage: qa | open\nscreens: 1440 and 390\nchecks: x\n")
        self.assertEqual(p.stdout.strip(), "line 2: PASS with an open finding")

    def test_good_report_is_ok(self):
        p = run("check-report", os.path.join(FIX, "report-good.md"))
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "ok"), p.stdout)

    def test_usage_error(self):
        self.assertEqual(run().returncode, 2)


if __name__ == "__main__":
    unittest.main()
