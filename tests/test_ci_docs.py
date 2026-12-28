"""The agents and the docs know the CI path: Devops fixes red CI on the PR branch or hands it back, the Builder fixes a
hand-back on its existing branch, and docs/design.md describes the watch, its back-off and its ci_fix_attempts setting."""
import os
import re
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


SYNCED = [("docs", "hub", "builder.md")] + [("agents", n) for n in (
    "builder.md", "agent-maker.md", "agent-researcher.md", "ui-tokens.md", "ui-components.md", "ui-layout.md",
    "ui-state.md", "ui-qa.md")]
STAYS_DRAFT = re.compile(r"(?i)\b(stays?|keep it|kept|remains?) a draft\b")


class ReadyPrTest(unittest.TestCase):
    """CI runs on a ready PR: the Builder marks it ready before it waits for CI."""

    def test_175f4879_pr_ready_comes_after_the_checks_and_before_the_ci_wait(self):
        for parts in [("agents", "shared", "hub-builder.md")] + SYNCED:
            with self.subTest(parts[-1]):
                t = " ".join(text(*parts).split())
                loop = t[t.index("Make the branch and open a draft PR"):]
                order = [loop.index(w) for w in ("full checks once", "push, `opsctl job pr-ready --pr <url>`",
                                                 "wait for CI", "`opsctl job qa-request`")]
                self.assertEqual(order, sorted(order))
                self.assertIn("all review fixes in one push", loop.lower())

    def test_175f4879_no_text_keeps_a_gated_pr_a_draft_without_the_exception(self):
        for parts in SYNCED + [("agents", "shared", "hub-builder.md"), ("docs", "hub", "guide.md"),
                               ("docs", "design.md")]:
            t = " ".join(text(*parts).split())
            for m in STAYS_DRAFT.finditer(t):
                with self.subTest(parts[-1], at=t[m.start() - 60:m.end() + 60]):
                    self.assertRegex(t[max(0, m.start() - 200):m.end() + 200], r"tests drafts|CI runs on drafts")

    def test_175f4879_the_builder_page_marks_ready_before_it_watches_ci(self):
        t = text("docs", "hub", "builder.md").split("## Finish", 1)[1].split("\n## ", 1)[0]
        self.assertLess(t.index("opsctl job pr-ready"), t.index("gh pr checks"))

    def test_175f4879_guide_and_design_say_when_ci_runs(self):
        for parts in (("docs", "hub", "guide.md"), ("docs", "design.md")):
            t = text(*parts)
            self.assertIn("ready_for_review", t, parts[-1])
            self.assertIn("opsctl job pr-ready", t, parts[-1])
            self.assertIn("--disable-auto" if parts[-1] == "design.md" else "auto-merge", t, parts[-1])


if __name__ == "__main__":
    unittest.main()
