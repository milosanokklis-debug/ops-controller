"""Minimal instructions F7: a stable role rule lives in the agent file, the listener prompt carries per-job facts."""
import os
import re
import unittest

from tests.test_agent_shared_sections import AGENTS, ROOT, read


def flat(text):
    return " ".join(text.split())


def section(name, title):
    """The '## <title>' section of agents/<name>, on one line."""
    return flat(read(os.path.join(ROOT, "agents", name)).split("\n## %s\n" % title, 1)[1].split("\n## ", 1)[0])


class AgentFileRulesTest(unittest.TestCase):
    """The rules the listener prompt used to repeat are in the Builders' own files."""

    def test_qa_kevin_section_says_when_and_how_to_ask(self):
        for name in AGENTS:
            with self.subTest(name):
                sec = section(name, "QA Kevin")
                self.assertRegex(sec, r"green CI.*critical: .*gate.* at the head.*opsctl job qa-request")
                self.assertRegex(sec, r"one `--pr` and `--sha` per PR")
                self.assertRegex(sec, r"test commands and their output")
                self.assertRegex(sec, r"PASS: `opsctl job done --pr")
                self.assertRegex(sec, r"FAIL: .*ask again")

    def test_pr83_draft_until_done(self):
        for name in AGENTS:
            with self.subTest(name):
                sec = section(name, "Hub adapter")
                self.assertIn("gh pr create --draft", sec)
                self.assertIn("`opsctl job done` marks the PR ready", sec)
                self.assertRegex(sec, r"Otherwise keep it a draft .*never merge or turn on auto-merge")

    def test_aff92f56_local_critical_reviewers(self):
        sec = section("local-builder.md", "Critical mode")
        self.assertRegex(sec, r"Before any destructive step .*snapshot or back up")
        self.assertEqual(set(re.findall(r"kit-code:[a-z-]+", sec)), {"kit-code:reviewer", "kit-code:verifier"})
        self.assertIn("`opsctl job finish` refuses until the latest record is both PASS", sec)


if __name__ == "__main__":
    unittest.main()
