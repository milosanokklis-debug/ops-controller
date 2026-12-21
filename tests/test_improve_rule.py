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


if __name__ == "__main__":
    unittest.main()
