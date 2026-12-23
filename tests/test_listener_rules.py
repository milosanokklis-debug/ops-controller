"""Minimal instructions F7: a stable role rule lives in the agent file, the listener prompt carries per-job facts."""
import os
import re
import unittest

from opsctl import agents
from tests.test_agent_shared_sections import AGENTS, ROOT, read
from tests.test_agents import job


def flat(text):
    return " ".join(text.split())


def hub_name(fname):
    """The hub agent name of agents/<fname>."""
    return "ops-builder" if fname == "builder.md" else fname[:-3]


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


class ListenerFactsTest(unittest.TestCase):
    """The start and resume prompts name the mode and QA Kevin, and point to the agent file for the rules."""

    QA = "## QA Kevin (required for this job)"
    # what the agent files say; the listener text must not repeat it
    RULES = ("--draft", "auto-merge", "opsctl job qa-request", "opsctl job review", "opsctl job done", "opsctl job finish",
             "opsctl job mode", "kit-code:verifier", "back up")

    def listener_text(self, j, qa):
        p = agents.prompt("builder", j, qa=qa)
        return "## Build mode: " + p.split("## Build mode: ", 1)[1].split("\n\nBuild it", 1)[0].split("\n\nDo it", 1)[0]

    def test_start_prompt_names_the_mode_and_qa_kevin_only(self):
        for agent in ("ops-builder", "local-builder"):
            for mode in ("light", "critical"):
                for qa in (False, True):
                    with self.subTest(agent=agent, mode=mode, qa=qa):
                        text = self.listener_text(job(mode=mode, agent=agent), qa)
                        self.assertTrue(text.startswith("## Build mode: %s\n" % mode))
                        self.assertIn("kit-code:dev-loop %s branch" % mode, text)
                        self.assertEqual(self.QA in text, qa and agent != "local-builder")
                        self.assertEqual([r for r in self.RULES if r in text], [])

    def test_the_sections_it_points_to_exist(self):
        for name in AGENTS + ("local-builder.md",):
            j = job(mode="critical", agent=hub_name(name))
            text = self.listener_text(j, True)
            named = re.findall(r"the ([A-Z][A-Za-z ]+) section of your system prompt", text)
            self.assertEqual(named, ["Critical mode"] + ["QA Kevin"] * (name != "local-builder.md"), name)
            for title in named:
                self.assertTrue(section(name, title), name)

    def test_resume_prompt_names_the_mode_and_qa_kevin_only(self):
        for mode in ("light", "critical"):
            for agent in ("ops-builder", "local-builder"):
                for qa in (False, True):
                    with self.subTest(agent=agent, mode=mode, qa=qa):
                        text = agents.resume_prompt("builder", job(mode=mode, agent=agent), qa=qa)
                        self.assertIn("Mode: %s" % mode, text)
                        self.assertEqual("QA Kevin required" in text, qa and agent != "local-builder")
                        self.assertEqual([r for r in self.RULES if r in text], [])

    def test_size_caps(self):
        words = lambda text: len(text.split())
        self.assertLessEqual(words(agents.QA_STAGE), 68)
        for cap, j in ((21, job(mode="light")), (54, job(mode="critical")),
                       (26, job(mode="critical", agent="local-builder"))):
            self.assertLessEqual(words(agents._build_mode(j)), cap, j)


if __name__ == "__main__":
    unittest.main()
