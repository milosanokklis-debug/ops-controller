"""Improve step: code-principles carries rule 14, dev-loop runs it as step 4b, and the other instructions point there."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KIT = "plugins/kit-code/"


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return f.read()


def flat(text):
    return " ".join(text.split())


class RuleAndStep(unittest.TestCase):
    def test_code_principles_has_rule_14(self):
        t = read(KIT + "skills/code-principles/SKILL.md")
        rule = flat(re.search(r"(?ms)^14\. \*\*Leave touched code better\.\*\*(.*?)^## ", t).group(1))
        self.assertIn("only code files the job already changes", rule)
        self.assertIn("Behaviour stays the same", rule)
        self.assertIn("Nothing needed improving", rule)
        self.assertRegex(t, r"(?m)^- \[ \] Improved:")
        self.assertIn("rule 14", t.split("---")[1])

    def test_dev_loop_runs_step_4b_between_4_and_5(self):
        t = read(KIT + "skills/dev-loop/SKILL.md")
        step = flat(re.search(r"(?ms)^4\. \*\*Implement\*\*.*?^4b\. \*\*Improve\.\*\*(.*?)^5\. ", t).group(1))
        self.assertIn("rule 14", step)
        self.assertIn("## Improved", step)

    def test_kit_files_point_to_the_rule(self):
        for path in (KIT + "skills/ponytail/SKILL.md", "plugins/kit-core/skills/build/SKILL.md",
                     KIT + "agents/coder.md", KIT + "agents/coder-lite.md"):
            self.assertRegex(read(path), r"rule 14|step 4b", path)


class Reviewers(unittest.TestCase):
    FILES = (KIT + "agents/reviewer.md", KIT + "agents/simplicity-reviewer.md", KIT + "agents/verifier.md",
             KIT + "skills/ponytail-review/SKILL.md", "agents/qa-kevin.md")

    def test_each_reviewer_names_the_step_and_keeps_it_in_scope(self):
        for path in self.FILES:
            t = flat(read(path))
            self.assertRegex(t, r"rule 14|`Improved`", path)
            self.assertIn("touched-file improvements are in scope", t.lower(), path)

    def test_qa_kevin_has_check_8_in_his_fail_list(self):
        t = read("agents/qa-kevin.md")
        self.assertRegex(t, r"(?m)^8\. \*\*Improved\b")
        self.assertIn("check 8", flat(t.split("## Your verdict")[1].split("Otherwise PASS")[0]))


class AgentsPoint(unittest.TestCase):
    FILES = tuple("agents/%s.md" % n for n in (
        "builder", "agent-maker", "agent-researcher", "local-builder", "ui-builder", "ui-forge", "ui-tokens",
        "ui-components", "ui-layout", "ui-state", "ui-qa", "bigbosssteven")) + (
        "skills/make-agent/templates/agent.md.tmpl",)

    def test_each_names_the_improve_step_without_the_old_wording(self):
        for path in self.FILES:
            t = flat(read(path))
            self.assertNotIn("smallest change that fully solves", t, path)
            self.assertIn("Improve step", t, path)

    def test_minimal_instructions_plan_keeps_the_rule(self):
        t = read("docs/plans/minimal-instructions.md")
        self.assertIn("rule 14", t.split("## Keep")[1].split("## How to cut")[0])


class ReviewerBriefs(unittest.TestCase):
    """Whoever briefs a reviewer or verifier hands over the `Improved` text, or a missing one fails a good build."""

    def test_each_critical_brief_carries_the_improved_text(self):
        for n in ("builder", "agent-maker", "agent-researcher", "ui-builder", "ui-forge"):
            t = flat(read("agents/%s.md" % n))
            self.assertIn("`Improved` text", t.split("each with only the diff")[1].split("Fix blockers")[0], n)
        t = read("plugins/kit-core/skills/build/SKILL.md")
        for start, end in (("2. End review:", "3. Fix every blocker"), ("5. Verifier:", "- MODE local:")):
            self.assertIn("`Improved` text", flat(t.split(start)[1].split(end)[0]), start)

    def test_verifier_gets_the_text_without_a_brief(self):
        self.assertIn("gh pr view", flat(read(KIT + "agents/verifier.md")))
        t = read("agents/local-builder.md")
        self.assertIn("`## Improved` text", flat(t.split("- Before `finish`:")[1].split("- Reviewers and")[0]))

    def test_improve_step_leaves_red_listed_tests_alone(self):
        t = read(KIT + "skills/dev-loop/SKILL.md")
        self.assertIn("Never edit a file a red commit lists", flat(t.split("4b. **Improve.**")[1].split("5. **")[0]))


if __name__ == "__main__":
    unittest.main()
