"""CLAUDE.md stays short, points to the hub docs and names only paths that exist."""
import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = re.compile(r"[\w.*-]+(/[\w.*-]*)+|[\w*-]+\.(md|py|sh|json|toml)")


class ClaudeMdTest(unittest.TestCase):
    def test_short_points_to_hub_docs_and_paths_exist(self):
        with open(os.path.join(ROOT, "CLAUDE.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertLessEqual(len(text.splitlines()), 60)
        self.assertEqual(text.count("How the hub works: `opsctl docs guide`."), 1)
        for want in ("`opsctl docs opsctl`", "`opsctl docs api`", "scripts/verify.sh"):
            self.assertIn(want, text)
        paths = [t for t in re.findall(r"`([^`\n]+)`", text) if PATH.fullmatch(t)]
        self.assertTrue(paths)
        self.assertEqual([p for p in paths if not glob.glob(os.path.join(ROOT, p))], [])


if __name__ == "__main__":
    unittest.main()
