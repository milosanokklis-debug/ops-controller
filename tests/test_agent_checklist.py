"""Job 046b069c step 1: docs/agent-checklist.md holds AC-01..AC-24 once each, in order, with their sources."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "docs", "agent-checklist.md")
LINKS = {
    "AC-01": ["https://code.claude.com/docs/en/sub-agents"],
    "AC-02": ["https://www.anthropic.com/engineering/building-effective-agents"],
    "AC-03": ["https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents"],
    "AC-04": ["https://cdn.openai.com/business-guides-and-resources/a-practical-guide-to-building-agents.pdf"],
    "AC-06": ["https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents",
              "https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices"],
    "AC-07": ["https://platform.claude.com/docs/en/build-with-claude/prompt-caching",
              "https://claude.com/blog/lessons-from-building-claude-code-prompt-caching-is-everything"],
    "AC-09": ["https://www.anthropic.com/engineering/multi-agent-research-system"],
    "AC-11": ["https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents"],
    "AC-12": ["https://www.anthropic.com/engineering/writing-tools-for-agents"],
    "AC-14": ["https://www.anthropic.com/engineering/multi-agent-research-system"],
    "AC-15": ["https://www.anthropic.com/engineering/multi-agent-research-system",
              "https://claude.com/blog/subagents-in-claude-code"],
    "AC-16": ["https://genai.owasp.org/llmrisk/llm01-prompt-injection/"],
    "AC-17": ["https://genai.owasp.org/llmrisk/llm062025-excessive-agency/"],
    "AC-19": ["https://www.anthropic.com/engineering/demystifying-evals-for-ai-agents"],
    "AC-22": ["https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents"],
}


def items():
    """{id: item text} in file order, from the lines that start an item (`- **AC-nn** ...`)."""
    with open(PATH) as f:
        text = f.read()
    parts = re.split(r"^- \*\*(AC-\d\d)\*\*", text, flags=re.M)
    return [(parts[i], parts[i + 1]) for i in range(1, len(parts), 2)]


class ChecklistTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(PATH), PATH)

    def test_ids_once_in_order(self):
        self.assertEqual([i for i, _ in items()], ["AC-%02d" % n for n in range(1, 25)])

    def test_ac24_proof_first(self):
        """proof-first step 8: AC-24 names the claim words, the 4 proof kinds and the size cap, under Code quality."""
        ac24 = dict(items())["AC-24"]
        for s in ("works", "working", "fixed", "passes", "passed", "pass", "safe", "green", "verified", "resolved",
                  "cmd", "ref", "metric", "link", "4000"):
            with self.subTest(s=s):
                self.assertRegex(ac24, r"\b%s\b" % s)
        with open(PATH) as f:
            goals = f.read().split("\n## Goals\n", 1)[1].split("\n## ", 1)[0]
        quality = next(l for l in goals.splitlines() if l.startswith("- **Code quality**"))
        self.assertIn("AC-24", quality)

    def test_ac18_names_the_gates(self):
        body = dict(items())["AC-18"]
        for gate in ("QA Kevin", "reviewers", "verifier", "BigBossSteven"):
            self.assertIn(gate, body)

    def test_links_kept(self):
        got = dict(items())
        for ac, links in LINKS.items():
            for link in links:
                with self.subTest(ac=ac, link=link):
                    self.assertIn(link, got[ac])


    def test_goals_section_and_ac23(self):
        """Job 31a03656 step 4: the Goals the improver measures every agent by, and AC-23 for instruction-following."""
        with open(PATH) as f:
            text = f.read()
        self.assertIn("\n## Goals\n", text)
        goals = text.split("\n## Goals\n", 1)[1].split("\n## ", 1)[0]
        for s in ("Code quality", "Model cheapness", "AC-09", "Instruction-following accuracy", "AC-23", "Security",
                  "AC-16", "AC-18", "token cost", "reliability"):
            with self.subTest(s=s):
                self.assertIn(s, goals)
        ac23 = dict(items())["AC-23"]
        for s in ("self-test pass rate", "rejects", "failure rate"):
            self.assertIn(s, ac23)
        with open(os.path.join(ROOT, "agents", "agent-improver.md")) as f:
            body = " ".join(f.read().split())
        self.assertIn("Each finding names its goal", body)
        self.assertIn("AC-01..AC-24", body)


if __name__ == "__main__":
    unittest.main()
