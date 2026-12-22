"""QA Kevin and the auditors file a finding that gets no fix as a GitHub issue."""
import os
import unittest

from opsctl import audit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUDITORS = ("hub-audit", "agent-audit", "agent-improver", "hub-improver")
FIELDS = ("opsctl job followup --kind", "--fingerprint", "--at <path:line>", "--problem", "--fix", "--proof-file")


def flat(text):
    return " ".join(text.split())


def agent(name):
    with open(os.path.join(ROOT, "agents", name + ".md"), encoding="utf-8") as f:
        return flat(f.read())


class KevinTest(unittest.TestCase):
    def test_kevin_files_each_non_blocking_note_on_a_pass_before_his_findings_file(self):
        verdict = agent("qa-kevin").split("## Your verdict")[1]
        rule = verdict.split("On a PASS, file each non-blocking note")[1].split("- Write the findings")[0]
        for need in FIELDS + ("--pr <url>", "`--kind security`", "public repo", "already linked"):
            self.assertIn(need, rule)


class AuditorTest(unittest.TestCase):
    def prompt(self, auditor):
        return flat(audit.session_prompt({"id": "j1", "auditor": auditor}, "agents/x.md", [], [], {}))

    def test_every_audit_prompt_files_a_proven_finding_that_gets_no_fix(self):
        for auditor in AUDITORS:
            p = self.prompt(auditor)
            for need in FIELDS + ("gets no fix job, owner handoff or project proposal", "same fingerprint",
                                  "`--kind security`"):
                self.assertIn(need, p, auditor)

    def test_a_fix_handoff_names_the_findings_issue_so_the_pr_closes_it(self):
        for auditor in AUDITORS:
            self.assertRegex(self.prompt(auditor), r"--label agent-finding.*name its URL in the handoff.*Closes #<n>")

    def test_ideas_and_owner_decisions_get_no_issue(self):
        for auditor in AUDITORS:
            self.assertIn("An idea without proof is not a finding: no issue", self.prompt(auditor))
        for auditor in ("agent-improver", "hub-improver"):
            self.assertIn('only in the notes as "owner decision, not changed": no finding and no issue', self.prompt(auditor))

    def test_each_auditor_file_points_to_the_command_without_repeating_it(self):
        for auditor in AUDITORS:
            text = agent(auditor)
            self.assertIn("`opsctl job followup`", text, auditor)
            self.assertNotIn("opsctl job followup --kind", text, auditor)


if __name__ == "__main__":
    unittest.main()
