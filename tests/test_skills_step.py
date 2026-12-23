"""The skills step of `opsctl setup`: this repo's skills/<name>/ trees copied to ~/.claude/skills/<name>/."""
import os
import tempfile
import unittest

from tests.test_setup import Box, snapshot


class SkillsTest(unittest.TestCase):
    """The skills step: every skills/<name>/ tree of the checkout copied to ~/.claude/skills/<name>/."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.here = os.path.join(self.tmp.name, "checkout")
        self.home = os.path.join(self.tmp.name, "home")
        os.makedirs(self.home)
        self.files = {os.path.join("ui-change", "SKILL.md"): "---\nname: ui-change\n---\nRules.\n",
                      os.path.join("x", "SKILL.md"): "---\nname: x\n---\n",
                      os.path.join("x", "references", "r.md"): "reference\n"}
        for rel, text in self.files.items():
            p = os.path.join(self.here, "skills", rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)

    def tearDown(self):
        self.tmp.cleanup()

    def skills(self, dry=False):
        import argparse
        import io
        from opsctl.setup import Setup
        out = io.StringIO()
        s = Setup(argparse.Namespace(dry_run=dry), {"HOME": self.home, "USER": "alice", "PATH": "/bin"}, out,
                  here=self.here)
        self.assertTrue(hasattr(s, "skills"), "setup has no skills step")
        s.skills()
        return out.getvalue()

    def installed(self, rel):
        return os.path.join(self.home, ".claude", "skills", rel)

    def test_AC_2_1_every_skill_file_is_installed(self):
        out = self.skills()
        for rel, text in self.files.items():
            with open(self.installed(rel)) as f:
                self.assertEqual(f.read(), text, rel)
        self.assertIn("[skills]", out)

    def test_AC_2_2_rerun_rewrites_nothing(self):
        self.skills()
        before = snapshot(os.path.join(self.home, ".claude", "skills"))
        out = self.skills()
        self.assertEqual(snapshot(os.path.join(self.home, ".claude", "skills")), before)
        self.assertIn("[skills] ok:", out)

    def test_AC_2_3_dry_run_writes_nothing(self):
        out = self.skills(dry=True)
        self.assertIn("[skills] would write: " + self.installed(os.path.join("ui-change", "SKILL.md")), out)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude", "skills")))

    def test_AC_2_4_a_users_own_skill_is_left_alone(self):
        mine = self.installed(os.path.join("mine", "SKILL.md"))
        os.makedirs(os.path.dirname(mine))
        with open(mine, "w") as f:
            f.write("my own\n")
        before = snapshot(os.path.dirname(mine))
        self.skills()
        self.assertEqual(snapshot(os.path.dirname(mine)), before)

    def test_AC_2_1_a_full_setup_run_installs_the_repos_skills(self):
        b = Box(self.tmp.name, "bob", os.path.join(self.tmp.name, "calls.jsonl"))
        b.sign_in("bob@example.com")
        p = b.run("--lane", "personal")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("[skills]", p.stdout)


if __name__ == "__main__":
    unittest.main()
