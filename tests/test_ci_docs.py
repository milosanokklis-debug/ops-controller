"""The agents and the docs know the CI path: Devops fixes red CI on the PR branch or hands it back, the Builder fixes a
hand-back on its existing branch, and docs/design.md describes the watch, its back-off and its ci_fix_attempts setting."""
import os
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def text(*parts):
    with open(os.path.join(HERE, *parts)) as f:
        return f.read()


class AgentsTest(unittest.TestCase):
    def test_AC_4_1_devops_knows_ci_push_and_handback(self):
        t = text("agents", "devops.md")
        self.assertIn("opsctl job ci-push", t)
        self.assertIn("opsctl job handback", t)
        self.assertIn("CI", t)

    def test_f2563334_devops_ci_push_any_job_pr(self):
        [para] = [p for p in text("agents", "devops.md").split("\n\n") if p.startswith("`ci-push` checks")]
        self.assertIn("any of the job's PRs", " ".join(para.split()))

    def test_devops_has_a_playbook_for_every_ci_fault(self):
        t = " ".join(text("agents", "devops.md").split())
        for want in ("git merge origin/<base>", "CHANGELOG.md", "keep both", "gh run rerun <id> --failed",
                     "gh run view <id> --log-failed", "workflow", "back-off", "fixed or not", "already open"):
            self.assertIn(want, t)
        self.assertIn("never hand ci to the owner", t.lower())
        self.assertNotIn("after `ci_fix_attempts`", t)

    def test_AC_4_1_builder_fixes_a_handback_on_its_existing_branch(self):
        t = text("agents", "builder.md").lower()
        self.assertIn("hand-back", t)
        self.assertIn("existing branch", t)


class DocsTest(unittest.TestCase):
    def test_AC_4_2_design_describes_the_ci_watch_and_its_setting(self):
        t = text("docs", "design.md")
        self.assertIn("## CI of a job's PR", t)
        self.assertIn("ci_fix_attempts", t)
        self.assertIn("default 3", t)
        self.assertIn("update-branch", t)
        self.assertIn("back-off", t)
        self.assertNotIn("then a HELPMEE", t)

    def test_AC_4_2_readme_lists_the_setting(self):
        self.assertIn("ci_fix_attempts", text("README.md"))
        self.assertNotIn("before a HELPMEE", text("README.md"))


if __name__ == "__main__":
    unittest.main()
