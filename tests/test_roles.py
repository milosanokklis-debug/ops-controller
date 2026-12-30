"""The role table, opsctl/roles.json: what an entry must hold, and what loading refuses."""
import json
import os
import tempfile
import unittest

from opsctl import agents, roles

GOOD = {"modes": [], "task": "Do it.", "model": None, "tools": None, "allow": None, "deny": []}


class RolesCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def load(self, **change):
        entry = {k: v for k, v in dict(GOOD, **change).items() if v is not Ellipsis}
        path = os.path.join(self.tmp.name, "roles.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"tester": entry}, f)
        return roles.load({"qa": ["Bash(git push*)"]}, path)["tester"]


class LoadTest(RolesCase):
    def test_a_group_name_becomes_its_rules_and_a_raw_rule_stays(self):
        self.assertEqual(self.load(deny=["qa", "Edit", "Bash(rm *)", "mcp__x__y"])["deny"],
                         ["Bash(git push*)", "Edit", "Bash(rm *)", "mcp__x__y"])

    def test_an_unknown_deny_group_is_named(self):
        with self.assertRaisesRegex(ValueError, "tester.*unknown deny group 'nope'.*qa"):
            self.load(deny=["nope"])

    def test_a_missing_or_unknown_field_is_named(self):
        for field in GOOD:
            with self.subTest(field), self.assertRaisesRegex(ValueError, "tester.*missing.*%s" % field):
                self.load(**{field: ...})
        with self.assertRaisesRegex(ValueError, "tester.*unknown.*colour"):
            self.load(colour="red")

    def test_a_wrong_value_is_named(self):
        for field, value in (("modes", ["manged"]), ("task", " "), ("model", "gpt"), ("tools", []), ("allow", []),
                             ("allow", "Bash"), ("deny", None), ("deny", [3])):
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, "tester.*%s" % field):
                self.load(**{field: value})


class TableTest(RolesCase):
    def test_a_role_can_be_open_for_classic_jobs(self):
        self.assertEqual(self.load(modes=["classic", "managed"])["modes"], ["classic", "managed"])

    def test_only_the_builders_devops_the_managed_planners_and_the_pm_are_launched_from_the_table(self):
        self.assertEqual({r: e["modes"] for r, e in agents.TABLE.items()},
                         {"builder": ["managed"], "ops-builder": ["classic"], "managed-planner": ["managed"],
                          "job-planner": ["managed"], "devops": ["managed"], "qa-kevin": [], "taskmaster": [], "pm": ["managed"]})

    def test_the_other_roles_keep_the_model_and_denies_of_their_classic_role(self):
        for role, rules in (("devops", agents.DEVOPS_DENY), ("qa-kevin", agents.QA_DENY),
                            ("taskmaster", agents.TASKMASTER_DENY)):
            with self.subTest(role):
                self.assertEqual(agents.TABLE[role]["model"], agents.ROLES[role][1])
                self.assertLessEqual(set(rules), set(agents.TABLE[role]["deny"]))

    def test_the_builder_task_holds_the_owners_three_rules_and_the_guide(self):
        task = agents.TABLE["builder"]["task"]
        for part in ("One pull request per repo", "same pull request", "GitHub quotas", "database reads", "the computer",
                     "PM", "HELPMEE", "opsctl docs guide"):
            self.assertIn(part, task)

    def test_devops_reads_its_page_first(self):
        self.assertIn("Read `opsctl docs devops` first", agents.TABLE["devops"]["task"])


class DocTest(RolesCase):
    def test_the_plan_explains_the_table_and_every_field_of_an_entry(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "docs", "plans", "minimal-instructions.md"), encoding="utf-8") as f:
            section = f.read().partition("\n## Base Claude and the role table\n")[2].partition("\n## ")[0]
        self.assertIn("`opsctl/roles.json`", section)
        for field in roles.FIELDS:
            self.assertIn("`%s`" % field, section)


del RolesCase

if __name__ == "__main__":
    unittest.main()
