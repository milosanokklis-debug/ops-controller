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

    def test_qualify_refusal_is_said(self):
        self.assertIn("qualify refuses a handoff that breaks the template", flat(read("agents", "qualifier.md")))
        self.assertIn("qualify refuses a handoff that breaks the template", flat(read("agents", "project-qualifier.md")))

    def test_notes_file_dated(self):
        self.assertEqual(read("docs", "agent-improver", "qualifier.md").splitlines()[0], "Last reviewed: 2026-12-11")

    def test_AC_2_1_template_block_identical(self):
        doc = BLOCK.search(read("docs", "handoff-template.md"))
        q = BLOCK.search(read("agents", "qualifier.md"))
        self.assertIsNotNone(doc, "no template block in docs/handoff-template.md")
        self.assertIsNotNone(q, "no template block in agents/qualifier.md")
        self.assertEqual(q.group(1), doc.group(1))

    def test_AC_2_2_still_stores_brief_agent_tier_reasoning_and_numbered_steps(self):
        q = flat(read("agents", "qualifier.md"))
        for want in ("opsctl job qualify --handoff-file", "--brief", "--agent", "--tier", "--reasoning"):
            self.assertIn(want, q)
        self.assertIn("--step i --of n", q)
        self.assertRegex(q, r"numbered 1\.\.n")
        self.assertNotIn("Build steps (each with a test that proves it)", q)  # the old free-form list is gone

    def test_AC_1_3_qualifier_picks_the_build_mode(self):
        q = flat(read("agents", "qualifier.md"))
        self.assertIn("--mode <light|critical>", q)
        self.assertIn("opsctl job qualify` refuses a call without `--agent`, `--tier` or `--mode`", q)
        for want in ("auth", "secrets", "deletion", "migrations", "deploy", "a contract between repos",
                     "400 changed lines", "When unsure, pick critical"):
            self.assertIn(want, q)

    def test_AC_2_3_per_builder_filling(self):
        q = flat(read("agents", "qualifier.md"))
        ui = q.split("stage-agent handoff", 1)
        local = q.split("local-builder handoff", 1)
        self.assertEqual(len(ui), 2, "no 'stage-agent handoff' rule")
        self.assertEqual(len(local), 2, "no 'local-builder handoff' rule")
        for want in ("dev-server command", "Context", "Check:"):
            self.assertIn(want, ui[1][:600], want)
        for want in ("Constraints", "Check:", "report"):
            self.assertIn(want, local[1][:600], want)


class RequiredAgentTierTest(unittest.TestCase):
    def test_AC_3_1_qualifier_says_agent_and_tier_are_required(self):
        q = flat(read("agents", "qualifier.md"))
        self.assertIn("Both are required", q)
        self.assertIn("one line of reasoning for each", q)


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



class EarlierFixesTest(unittest.TestCase):
    """590398cf: the Qualifier checks the board and the files' history, and the handoff carries what it found."""

    LINES = ("- Overlapping jobs: ", "- Do not undo: ", "- Carry forward: ")

    def test_590398cf_qualifier_checks_overlaps_and_earlier_fixes(self):
        for name in ("qualifier.md", "project-qualifier.md"):
            q = flat(read("agents", name))
            for want in ("opsctl job board", "opsctl job touched", "Overlapping jobs:", "Do not undo:",
                         "Carry forward:"):
                self.assertIn(want, q, (name, want))

    def test_590398cf_template_has_the_three_lines(self):
        block = BLOCK.search(read("docs", "handoff-template.md")).group(1)
        for want in self.LINES:
            self.assertIn(want, block)


class EvidenceLineTest(unittest.TestCase):
    """proof-first step 6: both Qualifiers write the Context Evidence line, and the template block has it."""
    def test_qualifiers_say_evidence_needs_a_file_line_or_command(self):
        for name in ("qualifier.md", "project-qualifier.md"):
            q = flat(read("agents", name))
            self.assertIn("- Evidence:", q, name)
            self.assertIn("file:line", q, name)

    def test_template_block_has_the_evidence_line(self):
        block = BLOCK.search(read("docs", "handoff-template.md")).group(1)
        self.assertIn("- Evidence:", block)


class RevisionRuleTest(unittest.TestCase):
    def test_revision_rewrites_the_handoff_file(self):
        for name in ("qualifier.md", "project-qualifier.md"):
            q = flat(read("agents", name))
            self.assertIn("rewrite the handoff file from the revised text before `opsctl job qualify`; never re-send the old file", q, name)
            self.assertIn("--handoff-unchanged", q, name)

if __name__ == "__main__":
    unittest.main()
