"""The Builder of an AI-managed project, from its launch: what its command refuses, its three rules, and where its question
goes. A classic job keeps the classic Builder. The limits themselves: test_pr_limit and test_rescap."""
import fnmatch
import re
import unittest

from opsctl import agents
from tests.test_board_pm import ManagedProject, PmCase


class ManagedBuilderTest(ManagedProject, PmCase):
    def launched(self, **kw):
        """The Command of the Builder the listener started."""
        self.building(**kw)
        self.assertEqual(self.roles(), ["builder"], self.logs)
        return self.launcher.launched[0][0]

    def denied(self, argv, tool, use):
        rules = [r[len(tool) + 1:-1] for r in argv[argv.index("--disallowedTools") + 1:] if r.startswith(tool + "(")]
        return any(fnmatch.fnmatchcase(use, r) for r in rules)

    def test_it_cannot_push_to_main_or_read_the_owners_ops_folder(self):
        argv = self.launched().argv
        for cmd in ("git push origin main", "ls ~/.config/ops", "cat ~/.config/ops/x"):
            self.assertTrue(self.denied(argv, "Bash", cmd), cmd)
        self.assertTrue(self.denied(argv, "Read", "~/.config/ops/x"))
        self.assertFalse(self.denied(argv, "Bash", "git push origin ops/j1"))

    def test_its_three_rules_name_the_command_the_caps_and_the_pm(self):
        cmd = self.launched()
        self.assertNotIn("--agent", cmd.argv)
        self.assertTrue(cmd.stdin.startswith(agents.TABLE["builder"]["task"]))
        rules = re.findall(r"^\d\. .*", agents.TABLE["builder"]["task"], re.M)
        self.assertEqual(len(rules), 3)
        for rule, words in zip(rules, (("One pull request per repo", "`opsctl job pr-open`"),
                                       ("GitHub", "database", "refusal is final", "PM raises"),
                                       ("PM first", "`opsctl job ask`", "HELPMEE"))):
            for w in words:
                self.assertIn(w, rule)
        self.assertIn("opsctl docs guide", cmd.stdin)

    def test_its_question_goes_to_the_pm_not_to_bigbosssteven_or_the_owner(self):
        jid = self.building()
        self.hub.ask(jid, "which port does the API use?")
        self.run_for(300)
        self.assertEqual(self.roles(), ["builder", "pm"])
        self.assertIn("which port", self.said())
        self.assertEqual(self.helpmees(), [])

    def test_a_classic_job_keeps_the_classic_builder(self):
        self.on_board = {}
        cmd = self.launched()
        self.assertTrue(cmd.stdin.startswith(agents.TABLE["ops-builder"]["task"]), cmd.stdin[:200])
        for text in ("pr-open", "rescap.py"):
            self.assertNotIn(text, " ".join(cmd.argv) + cmd.stdin)
        self.assertFalse(self.denied(cmd.argv, "Bash", "gh pr create --draft"))


del ManagedProject, PmCase

if __name__ == "__main__":
    unittest.main()
