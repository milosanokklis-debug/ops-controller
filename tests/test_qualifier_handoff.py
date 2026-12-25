"""agents/qualifier.md makes the Qualifier write the handoff in docs/handoff-template.md's template."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLOCK = re.compile(r"<!-- handoff-template:start -->\n(.*?)<!-- handoff-template:end -->", re.S)


def read(*parts):
    with open(os.path.join(ROOT, *parts)) as f:
        return f.read()


def flat(text):
    return " ".join(text.split())


class QualifierHandoffTest(unittest.TestCase):
    def test_checks_command_comes_from_the_repos_claude_md(self):
        item = ("- [ ] The repo's checks pass (proof: `<the full checks command from the repo's CLAUDE.md; "
                "when it has none, the one you found in the repo>`)")
        for parts in (("docs", "handoff-template.md"), ("agents", "qualifier.md"), ("agents", "project-qualifier.md")):
            text = read(*parts)
            self.assertNotIn("Run the checks with", text, parts)
            self.assertIn(item, BLOCK.search(text).group(1), parts)

    def test_notes_file_dated(self):
        self.assertEqual(read("docs", "agent-improver", "qualifier.md").splitlines()[0], "Last reviewed: 2026-12-11")

    def test_AC_2_2_still_stores_brief_agent_tier_and_reasoning(self):
        q = flat(read("agents", "qualifier.md"))
        for want in ("opsctl job qualify --handoff-file", "--brief", "--agent", "--tier", "--reasoning"):
            self.assertIn(want, q)

    def test_AC_2_3_per_builder_filling(self):
        q = flat(read("agents", "qualifier.md"))
        ui = q.split("One UI stage, picked or requested", 1)
        local = q.split("local-builder handoff", 1)
        self.assertEqual(len(ui), 2, "no 'One UI stage' rule")
        self.assertEqual(len(local), 2, "no 'local-builder handoff' rule")
        for want in ("dev-server command", "Context", "1440 and 390"):
            self.assertIn(want, ui[1][:600], want)
        for want in ("Constraints", "Check:", "report"):
            self.assertIn(want, local[1][:600], want)


class NarrowReadsTest(unittest.TestCase):
    def test_reading_rules_outside_the_template(self):
        q = BLOCK.sub("", read("agents", "qualifier.md"))
        m = re.search(r"(?ms)^## Reading\n(.*?)(?=^## |\Z)", q)
        self.assertIsNotNone(m, "no ## Reading section in agents/qualifier.md")
        for want in ("sed -n", "head", "wc -l", "~/.claude/projects", "run logs", "--depth 1"):
            self.assertIn(want, m.group(1))

    def test_later_stages_say_fresh_session(self):
        q = flat(read("agents", "qualifier.md"))
        self.assertNotIn("You are resumed", q)
        self.assertIn("fresh session", q)



if __name__ == "__main__":
    unittest.main()
