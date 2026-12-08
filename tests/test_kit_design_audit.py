"""Agent audit 2026-12-07 (rest): fixes in plugins/kit-design."""
import os
import re
import unittest

from tests.test_agents import frontmatter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT = os.path.join(ROOT, "plugins", "kit-design")


class ReadmeModels(unittest.TestCase):
    def test_readme_names_the_design_auditor_model_from_its_frontmatter(self):
        fm, _ = frontmatter(os.path.join(KIT, "agents", "design-auditor.md"))
        with open(os.path.join(KIT, "README.md")) as f:
            text = " ".join(f.read().split())
        m = re.search(r"read-only, (\w+)-model design-auditor", text)
        self.assertIsNotNone(m, text)
        self.assertEqual(m.group(1), fm["model"])


if __name__ == "__main__":
    unittest.main()
