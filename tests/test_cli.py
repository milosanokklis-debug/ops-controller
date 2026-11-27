import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class HelpTest(unittest.TestCase):
    def test_help_lists_subcommands(self):
        p = subprocess.run([sys.executable, "-m", "opsctl", "--help"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        for cmd in ("listen", "status", "init"):
            self.assertIn(cmd, p.stdout)


if __name__ == "__main__":
    unittest.main()
