"""Every role follows the written direction: who makes it, where it is recorded, and what each stage reads of it."""
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PARTS = {"layout", "navigation", "colors", "components", "motion"}
OWN = {"ui-tokens": {"colors"}, "ui-components": {"components", "motion"}, "ui-layout": {"layout", "navigation"},
       "ui-state": set(), "ui-qa": set()}


def flat(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return " ".join(f.read().split())


class StageAgentTest(unittest.TestCase):
    def rule(self, name):
        """The sentence of the agent that says what it reads of the direction."""
        found = re.findall(r"- `design/direction\.md`[^.]*\.", flat("agents", name + ".md"))
        self.assertEqual(len(found), 1, name)
        return found[0]

    def test_each_stage_agent_reads_only_its_own_rows(self):
        for name, own in OWN.items():
            self.assertEqual(set(re.findall(r"`(\w+)`", self.rule(name))) & PARTS, own, name)
        self.assertIn("the whole file", self.rule("ui-qa"))
        self.assertIn("nothing", self.rule("ui-state"))

    def test_ui_tokens_may_fix_a_pair_the_build_refuses(self):
        self.assertRegex(flat("agents", "ui-tokens.md"), r"`build` refuses.{0,120}STAGES\.md")

    def test_ui_qa_files_a_mismatch_with_its_owning_stage(self):
        text = flat("agents", "ui-qa.md")
        self.assertIn("`check: direction`", text)
        self.assertRegex(text, r"1440 and 390 shots with")

    def test_a_direction_finding_passes_check_report(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "qa-report.md")
            with open(path, "w") as f:
                f.write("FAIL\n\n## app/page.tsx\n- app/page.tsx:12 - the rail became a top bar | check: direction | "
                        "stage: layout | open\n\nscreens: home at 1440 and 390\nchecks: direction\n")
            r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "ui_qa.py"), "check-report", path],
                               capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "ok"), r.stderr)


class RecordTest(unittest.TestCase):
    def test_the_planners_run_the_method_and_record_the_whole_direction(self):
        for name, place in (("qualifier", "Context"), ("project-qualifier", "Context"), ("project-planner", "project doc")):
            text = flat("agents", name + ".md")
            i = text.index("~/.claude/skills/ui-stages/direction.md")
            near = text[max(0, i - 400):i + 400]
            for want in ("Picked direction:", "scratch folder", place):
                self.assertIn(want, near, name)

    def test_the_first_stage_writes_the_file_and_a_stage_with_neither_runs_the_method(self):
        text = flat("skills", "ui-stages", "art-direction.md")
        self.assertIn("The first stage writes it to `design/direction.md`", text)
        rules = flat("skills", "ui-stages", "SKILL.md")
        self.assertRegex(rules, r"finds neither .{0,60}runs the method itself")


if __name__ == "__main__":
    unittest.main()
