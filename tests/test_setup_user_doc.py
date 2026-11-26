"""docs/setup-user.md matches bootstrap.sh and is linked (run file step 4)."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*p):
    with open(os.path.join(ROOT, *p)) as f:
        return f.read()


def script_steps():
    m = re.search(r"^STEPS=\(([^)]*)\)", read("bootstrap.sh"), re.M)
    return m.group(1).split()


class SetupUserDocTest(unittest.TestCase):
    def test_AC_4_1_doc_names_every_step_and_the_command(self):
        doc = read("docs", "setup-user.md")
        steps = script_steps()
        self.assertEqual(len(steps), 12)
        for s in steps:
            self.assertIn("`%s`" % s, doc, s)
        self.assertIn("bash <(gh api repos/milosanokklis-debug/ops-controller/contents/bootstrap.sh "
                      "-H 'Accept: application/vnd.github.raw')", doc)
        self.assertIn("gh auth login", doc)
        low = doc.lower()
        for heading in ("this pc (personal)", "work pc (work lane)", "another user (--user-only)"):
            self.assertRegex(low, r"(?m)^#+ .*%s" % re.escape(heading), heading)
        for site in ("claude", "github", "cloudflare", "canvas", "google", "microsoft"):
            self.assertIn(site, low, site)
        for words in ("--dry-run", "--only", "--from", "bootstrap.state", "run it again"):
            self.assertIn(words, low, words)
        self.assertRegex(doc, r"(?m)^1\. ")

    def test_AC_4_2_linked_from_readme_and_owner_steps(self):
        self.assertIn("docs/setup-user.md", read("README.md"))
        self.assertIn("setup-user.md", read("docs", "owner-steps.md"))


if __name__ == "__main__":
    unittest.main()
