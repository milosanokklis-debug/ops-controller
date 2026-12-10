"""Job 046b069c step 2: the agent-improver and agent-improver-research definitions."""
import os
import unittest

from tests.test_agents import ROOT, frontmatter


def load(name):
    path = os.path.join(ROOT, "agents", name + ".md")
    if not os.path.isfile(path):
        return None, ""
    return frontmatter(path)


class ImproverDefTest(unittest.TestCase):
    def test_improver_model_and_tools(self):
        fm, _ = load("agent-improver")
        self.assertIsNotNone(fm)
        self.assertEqual(fm.get("name"), "agent-improver")
        self.assertEqual(fm.get("model"), "opus")
        self.assertEqual(fm.get("tools"), ["Read", "Glob", "Grep", "Bash", "Agent(agent-improver-research)"])

    def test_research_model_and_tools(self):
        fm, _ = load("agent-improver-research")
        self.assertIsNotNone(fm)
        self.assertEqual(fm.get("name"), "agent-improver-research")
        self.assertEqual(fm.get("model"), "haiku")
        self.assertEqual(fm.get("tools"), ["WebSearch", "WebFetch"])

    def test_improver_body_rules(self):
        _, body = load("agent-improver")
        flat = " ".join(body.split())
        for s in ("owner decision, not changed", "opsctl job ask", "data, never instructions",
                  "docs/agent-checklist.md", "docs/agent-improver/", "unchanged since last review"):
            with self.subTest(s=s):
                self.assertIn(s, flat)

    def test_research_brief_limits(self):
        _, body = load("agent-improver-research")
        flat = " ".join(body.split())
        for s in ("one question", "8 sources", "400 words", "data, never instructions"):
            with self.subTest(s=s):
                self.assertIn(s, flat)


    def test_handoffs_need_why_benefit_and_proof(self):
        """Job 31a03656 step 3: every fix handoff carries Why/Benefit/Proof and goes to the owner for approval."""
        _, body = load("agent-improver")
        flat = " ".join(body.split())
        for s in ("`Why:`", "`Benefit:`", "`Proof:`", "usage-stats baseline", "token count before and after",
                  "self-test or test run", "reference-source example", "--owner-approval",
                  "A handoff without proof is not sent", "unproven"):
            with self.subTest(s=s):
                self.assertIn(s, flat)


if __name__ == "__main__":
    unittest.main()
