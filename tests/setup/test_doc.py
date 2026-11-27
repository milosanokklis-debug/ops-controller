"""docs/setup-user.md matches setup.sh (run file step 3)."""
import os
import re
import unittest

from tests.setup import fakes

COMMAND = ("bash <(gh api repos/milosanokklis-debug/ops-controller/contents/setup.sh "
           "-H 'Accept: application/vnd.github.raw')")


def read(*p):
    with open(os.path.join(fakes.ROOT, *p)) as f:
        return f.read()


class DocTest(unittest.TestCase):
    def test_AC_3_1_doc_shows_the_command_and_every_step(self):
        doc = read("docs", "setup-user.md")
        steps = re.search(r"^STEPS=\(([^)]*)\)", read("setup.sh"), re.M).group(1).split()
        self.assertIn("gh auth login --hostname github.com --git-protocol https --web", doc)
        self.assertIn(COMMAND, doc)
        for s in steps:
            self.assertRegex(doc, r"`%s`" % re.escape(s), s)
        low = doc.lower()
        for words in ("--dry-run", "--only", "--from", "--user-only", "--lane work", "setup.state",
                      "api token", "sk-ant-oat01", "0600", "redirect uri", "needs you"):
            self.assertIn(words, low, words)
        self.assertNotIn("bootstrap", low)
        for w in ("new_ai" + "_setup", "agent" + "-kit"):
            self.assertNotIn(w, doc)


if __name__ == "__main__":
    unittest.main()
