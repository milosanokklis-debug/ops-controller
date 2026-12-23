"""The emil-design-eng digest: a short agent copy of the upstream skill, with its LICENSE, loaded by the ui-forge roles."""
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

    def test_ui_forge_roles_preload_only_the_digest(self):
        for role in ("builder", "fx"):
            fm, body = frontmatter(os.path.join(ROOT, "agents", "ui-forge-%s.md" % role))
            skills = fm.get("skills") or []
            self.assertIn("kit-design:emil-design-eng-digest", skills)
            self.assertNotIn("kit-design:emil-design-eng", skills)


if __name__ == "__main__":
    unittest.main()
