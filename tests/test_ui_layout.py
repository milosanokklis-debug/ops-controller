"""scripts/ui_layout.py: check-routes on the good and bad fixtures."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "ui_layout.py")
FIX = os.path.join(ROOT, "tests", "fixtures", "ui_layout")


def run(*args):
    p = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)
    return p.returncode, p.stdout.strip()


class CheckRoutesTest(unittest.TestCase):
    def test_good_routes_are_ok(self):
        self.assertEqual(run("check-routes", os.path.join(FIX, "good", "routes.md")), (0, "ok"))

    def test_bad_routes_name_each_gap(self):
        code, out = run("check-routes", os.path.join(FIX, "bad", "routes.md"))
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["(app)/settings: missing loading", "(app)/settings: missing mobile",
                                            "/reports: missing layout"])

    def test_missing_file_and_no_table_exit_1(self):
        code, out = run("check-routes", os.path.join(FIX, "nope.md"))
        self.assertEqual(code, 1)
        self.assertIn("nope.md", out)
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
            f.write("# Routes\n\nnothing yet\n")
        try:
            code, out = run("check-routes", f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual(code, 1)
        self.assertIn("no route table", out)

    def test_usage_exits_2(self):
        self.assertEqual(run()[0], 2)


class FixtureShellTest(unittest.TestCase):
    shell = os.path.join(FIX, "shell")

    def test_shell_uses_tokens_only(self):
        tool = os.path.join(ROOT, "scripts", "ui_components.py")
        p = subprocess.run([sys.executable, tool, "check-source", os.path.join(self.shell, "shell.css"),
                            os.path.join(self.shell, "index.html")], capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout.strip()), (0, "ok"), p.stdout)

    def test_shell_has_sidebar_mobile_nav_and_breadcrumb(self):
        with open(os.path.join(self.shell, "index.html"), encoding="utf-8") as f:
            html = f.read()
        for want in ('<nav class="sidebar"', '<nav class="mobile-nav"', 'aria-label="Breadcrumb"', 'aria-current="page"'):
            self.assertIn(want, html)

    def test_screenshots_exist_at_both_widths(self):
        for name in ("shell-1440.png", "shell-390.png"):
            self.assertGreater(os.path.getsize(os.path.join(FIX, "screens", name)), 5 * 1024, name)


if __name__ == "__main__":
    unittest.main()
