"""The emil-design-eng digest: a short agent copy of the upstream skill, with its LICENSE."""
import os
import unittest

from tests.test_agents import frontmatter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIGEST = os.path.join(ROOT, "plugins", "kit-design", "skills", "emil-design-eng-digest")
UPSTREAM = os.path.join(ROOT, "plugins", "kit-design", "skills", "emil-design-eng")


class EmilDigestTest(unittest.TestCase):
    def test_digest_is_short_named_and_licensed(self):
        path = os.path.join(DIGEST, "SKILL.md")
        self.assertTrue(os.path.isfile(path), path)
        fm, _ = frontmatter(path)
        self.assertEqual(fm.get("name"), "emil-design-eng-digest")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertLess(len(text.splitlines()), 150)
        self.assertNotIn("Initial Response", text)
        self.assertIn("kit-design:emil-design-eng", text)
        self.assertIn("Emil Kowalski", text)
        self.assertIn("github.com/emilkowalski/skills", text)
        with open(os.path.join(DIGEST, "LICENSE"), "rb") as a, open(os.path.join(UPSTREAM, "LICENSE"), "rb") as b:
            self.assertEqual(a.read(), b.read())


if __name__ == "__main__":
    unittest.main()
