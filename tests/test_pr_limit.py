"""One pull request per repo for a managed Builder's job (opsctl/prlimit.py): `opsctl job pr-open` opens it, and review,
qa-request and done refuse a second one made some other way. Classic jobs work as before."""
import io
import json
import os
import unittest
from unittest import mock

from tests.test_managed_launch import SID, TableLaunchTest, job
from tests.test_multirepo import A, B, JobCase

from opsctl import agents

A2 = "https://github.com/me/app/pull/11"
NEW = {"me/app": "https://github.com/me/app/pull/50", "me/site": "https://github.com/me/site/pull/51"}


class ManagedCase(JobCase):
    managed = True

    def setUp(self):
        super().setUp()
        self.w.multi_repo = True
        self.body = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "handoff_local.md")
        self.list_fails = self.create_fails = False

    def gh(self, argv):
        if argv[:2] == ["pr", "list"] and self.list_fails:
            self.gh_calls.append(list(argv))
            return 1, "HTTP 502"
        if argv[:2] == ["pr", "create"]:
            self.gh_calls.append(list(argv))
            if self.create_fails:
                return 1, "must first push the current branch"
            url = NEW[argv[argv.index("-R") + 1]]
            self.states[url] = "OPEN"
            return 0, "Creating pull request\n%s\n" % url
        return super().gh(argv)

    def run_(self, role, *argv):
        out = io.StringIO()
        env = {"OPSCTL_ROLE": role, "OPSCTL_JOB_ID": self.jid, "OPSCTL_SETTINGS": "/nonexistent/settings.json"}
        if self.managed:
            env["OPSCTL_BOARD_ID"] = "board1"
        rc = self.jobcli.main(list(argv), env=env, hub=self.hub, out=out, gh=self.gh)
        return rc, out.getvalue()

    def open_(self, repo, *more):
        return self.run_("builder", "pr-open", "--repo", repo, "--title", "T", "--body-file", self.body, *more)

    def created(self):
        return [c for c in self.gh_calls if c[:2] == ["pr", "create"]]

    def refused(self, repo, *parts):
        rc, out = self.open_(repo)
        self.assertEqual((rc, self.created()), (2, []), out)
        for part in parts:
            self.assertIn(part, out)


class OpenTest(ManagedCase):
    def test_it_opens_the_pr_from_the_jobs_branch_and_records_it(self):
        rc, out = self.open_("me/app", "--draft")
        self.assertEqual(rc, 0, out)
        self.assertIn(NEW["me/app"], out)
        self.assertEqual(self.created(), [["pr", "create", "-R", "me/app", "--head", "ops/%s" % self.jid, "--title", "T",
                                           "--body-file", self.body, "--draft"]])
        self.assertEqual(self.w.jobs[self.jid]["pr_urls"], [NEW["me/app"]])

    def test_a_recorded_pr_refuses_a_second_on_its_repo_and_the_other_repo_still_opens(self):
        self.hub.progress(self.jid, "PR opened", pr_urls=[A])
        self.refused("me/app", A, "ops/%s" % self.jid, "opsctl job ask")
        self.refused("ME/App", A)
        rc, out = self.open_("me/site")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["pr_urls"], [A, NEW["me/site"]])
        self.refused_again("me/site")

    def refused_again(self, repo):
        made = len(self.created())
        self.assertEqual(self.open_(repo)[0], 2)
        self.assertEqual(len(self.created()), made)

    def test_an_unrecorded_pr_on_the_jobs_branch_counts_in_every_state(self):
        for state in ("OPEN", "MERGED", "CLOSED"):
            with self.subTest(state):
                self.states = {A2: state}
                self.refused("me/app", A2)

    def test_a_dropped_pr_does_not_count_until_it_is_open_again(self):
        self.hub.progress(self.jid, "PR opened", pr_urls=[A])
        self.states = {A: "CLOSED"}
        self.assertEqual(self.run_("builder", "pr-drop", "--pr", A, "--reason", "wrong approach")[0], 0)
        self.states = {A: "OPEN"}
        self.refused("me/app", A)
        self.states = {A: "CLOSED"}
        rc, out = self.open_("me/app")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["pr_urls"], [A, NEW["me/app"]])

    def test_a_failed_list_opens_nothing(self):
        self.list_fails = True
        self.refused("me/app", "cannot list")

    def test_a_repo_that_is_not_the_jobs_is_refused(self):
        self.refused("me/lib", "me/app, me/site")
        self.refused("nonsense")
        self.assertEqual(self.gh_calls, [])

    def test_a_failed_create_is_told_and_records_nothing(self):
        self.create_fails = True
        rc, out = self.open_("me/app")
        self.assertEqual(rc, 2, out)
        self.assertIn("must first push", out)
        self.assertFalse(self.w.jobs[self.jid].get("pr_urls"))

    def test_only_the_builder_may_run_it(self):
        for role in ("devops", "qa-kevin", "qualifier", "steven"):
            self.assertEqual(self.run_(role, "pr-open", "--repo", "me/app", "--title", "T", "--body-file", self.body)[0], 2)
        self.assertEqual(self.created(), [])


class ClassicOpenTest(ManagedCase):
    managed = False

    def test_a_classic_job_keeps_gh_pr_create(self):
        self.refused("me/app", "gh pr create")


class SecondPrTest(ManagedCase):
    """A second PR on me/app that pr-open did not open."""

    def state(self):
        return self.w.jobs[self.jid]["state"]

    def held(self, *argv):
        before = self.state()
        rc, out = self.run_("builder", *argv)
        self.assertEqual((rc, self.state()), (2, before), out)
        for part in (A, A2, "opsctl job pr-drop", "opsctl job ask"):
            self.assertIn(part, out)

    def drop(self, pr):
        self.states[pr] = "CLOSED"
        rc, out = self.run_("builder", "pr-drop", "--pr", pr, "--reason", "opened twice")
        self.assertEqual(rc, 0, out)

    def test_review_refuses_two_named_prs_until_one_is_dropped(self):
        self.held("review", "--pr", A, "--pr", A2)
        self.drop(A2)
        rc, out = self.run_("builder", "review", "--pr", A)
        self.assertEqual((rc, self.state()), (0, "review"), out)

    def test_review_counts_the_recorded_pr(self):
        self.hub.progress(self.jid, "PR opened", pr_urls=[A])
        self.held("review", "--pr", A2)
        self.held("review", "--pr", A2, "--pr", B)
        self.drop(A2)
        rc, out = self.run_("builder", "review", "--pr", A, "--pr", B)
        self.assertEqual(rc, 0, out)

    def test_qa_request_and_done_refuse_it_until_one_is_dropped(self):
        self.run_("builder", "review", "--pr", A)
        self.hub.progress(self.jid, "one more", pr_urls=[A, A2])
        with mock.patch.object(self.jobcli, "_qa_required", return_value=True):
            self.held("qa-request", "--pr", A, "--sha", "a" * 40, "--results-file", self.body)
        self.states = {A: "MERGED", A2: "OPEN"}
        self.held("done", "--pr", A)
        self.drop(A2)
        rc, out = self.run_("builder", "done", "--pr", A)
        self.assertEqual((rc, self.state()), (0, "done"), out)

    def test_a_drop_note_does_not_excuse_an_open_pr(self):
        self.hub.progress(self.jid, "PR dropped: %s (said so)" % A2)
        self.states = {A2: "OPEN"}
        self.held("review", "--pr", A, "--pr", A2)

    def test_a_pr_of_another_repo_is_still_not_dropped(self):
        other = "https://github.com/me/lib/pull/9"
        self.states = {other: "CLOSED"}
        self.assertEqual(self.run_("builder", "pr-drop", "--pr", other, "--reason", "r")[0], 2)

    def test_a_job_with_a_fast_fix_pr_of_devops_still_finishes(self):
        self.run_("builder", "review", "--pr", A)
        self.hub.progress(self.jid, "devops: fix PR %s for me/app (auto-merge on)" % A2)
        self.states = {A: "MERGED"}
        rc, out = self.run_("builder", "done", "--pr", A)
        self.assertEqual((rc, self.state()), (0, "done"), out)


class ClassicSecondPrTest(ManagedCase):
    managed = False

    def test_a_classic_job_may_have_two_prs_on_one_repo(self):
        rc, out = self.run_("builder", "review", "--pr", A, "--pr", A2)
        self.assertEqual(rc, 0, out)
        self.states = {A: "MERGED", A2: "MERGED"}
        rc, out = self.run_("builder", "done", "--pr", A)
        self.assertEqual((rc, self.w.jobs[self.jid]["state"]), (0, "done"), out)

    def test_an_unrecorded_pr_is_still_not_dropped(self):
        self.states = {A2: "CLOSED"}
        self.assertEqual(self.run_("builder", "pr-drop", "--pr", A2, "--reason", "r")[0], 2)


class DenyTest(unittest.TestCase):
    ENV = TableLaunchTest.ENV
    after, refused = TableLaunchTest.after, TableLaunchTest.refused

    def test_the_managed_builder_opens_a_pr_only_with_pr_open(self):
        launch = lambda **kw: agents.command("builder", job(), cwd="/w", session_id=SID, env=self.ENV, **kw).argv
        managed, table, old = launch(managed=True), launch(table=True), launch()
        for cmd in ("gh pr create", "gh pr create --draft --title x", "gh pr new --title x", "cd /w && gh pr create -d",
                    "gh pr -R me/app create --title x", "gh pr --repo me/app new -t x", "gh -R me/app pr create --title x"):
            self.assertTrue(self.refused(managed, cmd), cmd)
            self.assertFalse(self.refused(table, cmd) or self.refused(old, cmd), cmd)
        for cmd in ("gh pr view 1 --json createdAt", "gh pr -R me/app view 1 --json createdAt", "gh pr list",
                    "opsctl job pr-open --repo me/app --title x --body-file b", "gh pr edit 1 --title new",
                    'gh pr -R me/app comment 1 --body "we create a new file"', "gh issue create --title x"):
            self.assertFalse(self.refused(managed, cmd), cmd)


del JobCase, TableLaunchTest  # their own tests run in their own modules

if __name__ == "__main__":
    unittest.main()
