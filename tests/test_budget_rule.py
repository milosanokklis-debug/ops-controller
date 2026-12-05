"""Resource budget: the kit, the Qualifier and QA Kevin carry the rule that a new loop, poll, cron or query states its
expected reads per day and is checked against the hub's D1 budget."""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = {"code-principles": "plugins/kit-code/skills/code-principles/SKILL.md",
         "dev-loop": "plugins/kit-code/skills/dev-loop/SKILL.md",
         "qualifier": "agents/qualifier.md", "qa-kevin": "agents/qa-kevin.md"}


def read(name):
    with open(os.path.join(ROOT, FILES[name])) as f:
        return f.read()


class BudgetRuleTest(unittest.TestCase):
    def test_each_file_names_reads_per_day(self):
        for name in FILES:
            self.assertIn("reads per day", read(name), name)

    def test_code_principles_has_the_rule(self):
        t = read("code-principles")
        self.assertRegex(t, r"\*\*Resource budget\.\*\*")
        self.assertIn("budget/d1-budget.json", t)
        self.assertIn("5M", t)
        self.assertIn("hidden", t)

    def test_dev_loop_bounds_check_parallelism(self):
        t = read("dev-loop")
        self.assertIn("OPSCTL_CHECK_JOBS", t)
        self.assertIn("nice -n 10", t)

    def test_qualifier_makes_it_critical(self):
        self.assertIn("a new or changed loop, poll, cron or hub DB query", read("qualifier"))

    def test_qa_kevin_has_a_numbered_budget_check(self):
        t = read("qa-kevin")
        self.assertRegex(t, r"(?m)^5\. \*\*Budget\.\*\*")
        self.assertIn("budget/d1-budget.json", t)
        self.assertRegex(t, re.compile(r"FAIL on [^\n]*budget", re.I))
