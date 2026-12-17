"""scripts/ui_state.py: check-data on the good and bad fixtures."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "ui_state.py")
FIX = os.path.join(ROOT, "tests", "fixtures", "ui_state")


def run(*args):
    p = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)
    return p.returncode, p.stdout.strip()


class CheckDataTest(unittest.TestCase):
    def test_good_data_is_ok(self):
        self.assertEqual(run("check-data", os.path.join(FIX, "good", "data.md")), (0, "ok"))

    def test_bad_data_names_each_gap(self):
        code, out = run("check-data", os.path.join(FIX, "bad", "data.md"))
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines(), ["/projects/new: missing owner", "/projects/new: missing empty",
                                            "/activity: missing error"])

    def test_missing_file_and_no_table_exit_1(self):
        code, out = run("check-data", os.path.join(FIX, "nope.md"))
        self.assertEqual(code, 1)
        self.assertIn("nope.md", out)
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as f:
            f.write("# Data\n\nnothing yet\n")
        try:
            code, out = run("check-data", f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual(code, 1)
        self.assertIn("no data table", out)

    def test_usage_exits_2(self):
        self.assertEqual(run()[0], 2)


if __name__ == "__main__":
    unittest.main()
