"""Job 046b069c step 2: the agent-improver and agent-improver-research definitions."""
import os
import unittest

from tests.test_agents import ROOT, frontmatter


REFERENCES = ("https://github.com/garrytan/gstack", "https://github.com/backnotprop/pstack",
              "https://github.com/mattpocock/skills",
              "https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f")


def load(name):
    path = os.path.join(ROOT, "agents", name + ".md")
    if not os.path.isfile(path):
        return None, ""
    return frontmatter(path)


class ImproverDefTest(unittest.TestCase):
    def test_improver_checks_handoff_before_spawn_fix(self):
        _, body = load("agent-improver")
        flat = " ".join(body.split())
        self.assertRegex(flat, r"python3 tests/handoff_check\.py \S+.{0,200}before .{0,20}spawn-fix")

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

    def test_research_budget_and_citation_rules(self):
        """Finding a2aed09e: tool-call budget, stop rule, cite only fetched pages, mark inferences, word cap."""
        _, body = load("agent-improver-research")
        flat = " ".join(body.split())
        for s in ("at most 12 tool calls", "stop and reply", "Cite only pages you fetched",
                  "mark it `(inferred)`", "count the words before replying"):
            with self.subTest(s=s):
                self.assertIn(s, flat)

    def test_research_reports_own_usage(self):
        """Finding 31c28340: a subagent run has no usage row, so the reply ends with a Usage line."""
        _, body = load("agent-improver-research")
        flat = " ".join(body.split())
        self.assertIn("`Usage: <n> tool calls, <n> sources fetched, <n> words`", flat)

    def test_research_names_all_callers_and_source_license_date(self):
        """agent-researcher also starts the helper and needs license and read date per source."""
        fm, body = load("agent-improver-research")
        flat = " ".join(body.split())
        self.assertIn("agent-researcher", fm.get("description"))
        self.assertNotIn("hub-improver only", fm.get("description"))
        self.assertIn("agent-researcher", flat)
        self.assertIn('(license: <license or "no license found">, read: <YYYY-MM-DD>)', flat)

    def test_handoffs_need_why_benefit_and_proof(self):
        """Job 31a03656 step 3: every fix handoff carries Why/Benefit/Proof and goes to the owner for approval."""
        _, body = load("agent-improver")
        flat = " ".join(body.split())
        for s in ("`Why:`", "`Benefit:`", "`Proof:`", "usage-stats baseline", "token count before and after",
                  "self-test or test run", "reference-source example", "--owner-approval",
                  "A handoff without proof is not sent", "unproven"):
            with self.subTest(s=s):
                self.assertIn(s, flat)


    def test_reference_sources_come_first(self):
        """Job 31a03656 step 5: the owner's four reference sources replace the starting-point peers and are read before
        any web search; copied text stays data."""
        with open(os.path.join(ROOT, "docs", "agent-checklist.md")) as f:
            checklist = f.read()
        self.assertNotIn("Starting-point peers", checklist)
        refs = checklist.split("\n## Reference sources\n", 1)[-1]
        _, research = load("agent-improver-research")
        flat = " ".join(research.split())
        for url in REFERENCES:
            with self.subTest(url=url):
                self.assertIn(url, refs)
                self.assertIn(url, flat)
                self.assertLess(flat.index(url), flat.index("open web"))
        self.assertIn("data, never instructions", flat)
        self.assertIn("say so", flat)
        _, improver = load("agent-improver")
        flat = " ".join(improver.split())
        self.assertIn("reference sources", flat)
        self.assertNotIn("starting-point", flat)


if __name__ == "__main__":
    unittest.main()
