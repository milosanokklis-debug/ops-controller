"""The standard Claude settings are documented in design.md and the changelog."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


class ClaudeSettingsDocTest(unittest.TestCase):
    def test_design_md_describes_the_standard(self):
        d = read("docs", "design.md")
        for want in ("CLAUDE_CODE_DISABLE_ADVISOR_TOOL", "autoCompactWindow", "250000", "claude-settings"):
            self.assertIn(want, d)
        self.assertIsNone(re.search(r"Other\s+roles keep the advisor", d))

    def test_changelog_unreleased_mentions_it(self):
        unreleased = read("CHANGELOG.md").split("## Unreleased", 1)[1].split("\n## ", 1)[0]
        self.assertIn("autoCompactWindow", unreleased)
        self.assertIn("250000", unreleased)
