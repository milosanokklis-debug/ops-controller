"""CI of a hub job's PR: opsctl/ci.py reads `gh pr view --json` (gh 2.46 has no `gh pr checks --json`), and the
ci_fix_attempts setting sets how many tries pass before the listener's back-off grows."""
import json
import os
import unittest

from tests.fakes import tmpdir

try:
    from opsctl import ci
except ImportError:  # red: the module does not exist yet
    ci = None


def run(name, conclusion="SUCCESS", status="COMPLETED", url=None):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion,
            "detailsUrl": url or "https://github.com/me/app/actions/runs/1/job/%s" % name, "completedAt": "2026-11-28T01:00:00Z"}


def ctx(name, state):
    return {"__typename": "StatusContext", "context": name, "state": state, "targetUrl": "https://ci.example/%s" % name}


def view(checks, mergeable="MERGEABLE", **kw):
    v = {"state": "OPEN", "headRefName": "ops/j1", "headRefOid": "a" * 40, "baseRefName": "main",
         "isCrossRepository": False, "mergeable": mergeable, "statusCheckRollup": checks}
    v.update(kw)
    return v


class ReadTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(ci, "opsctl.ci is missing")

    def test_AC_1_1_failed_check_is_red_with_names_and_links(self):
        r = ci.read(view([run("gitleaks"), run("verify", "FAILURE", url="https://github.com/me/app/actions/runs/7")]))
        self.assertEqual(r["status"], "red")
        self.assertEqual(r["failing"], [{"name": "verify", "url": "https://github.com/me/app/actions/runs/7"}])
        self.assertEqual((r["head"], r["branch"], r["base"]), ("a" * 40, "ops/j1", "main"))
        self.assertTrue(r["open"])
        self.assertFalse(r["cross"])

    def test_AC_1_1_status_context_error_and_cancelled_runs_are_red(self):
        r = ci.read(view([ctx("ci/legacy", "ERROR"), run("build", "CANCELLED"), run("lint", "TIMED_OUT")]))
        self.assertEqual(r["status"], "red")
        self.assertEqual([f["name"] for f in r["failing"]], ["ci/legacy", "build", "lint"])

    def test_AC_1_2_green_pending_conflict(self):
        self.assertEqual(ci.read(view([run("a"), run("b", "SKIPPED"), run("c", "NEUTRAL"), ctx("d", "SUCCESS")]))["status"],
                         "green")
        self.assertEqual(ci.read(view([]))["status"], "green")
        self.assertEqual(ci.read(view([run("a"), run("b", None, "IN_PROGRESS")]))["status"], "pending")
        self.assertEqual(ci.read(view([run("a"), run("b", None, "QUEUED")]))["status"], "pending")
        self.assertEqual(ci.read(view([ctx("d", "PENDING")]))["status"], "pending")
        self.assertEqual(ci.read(view([run("a")], mergeable="CONFLICTING"))["status"], "conflict")
        self.assertEqual(ci.read(view([run("a")], mergeable="UNKNOWN"))["status"], "green")

    def test_AC_1_2_a_failure_wins_over_pending(self):
        r = ci.read(view([run("a", "FAILURE"), run("b", None, "IN_PROGRESS")]))
        self.assertEqual(r["status"], "red")

    def test_AC_1_2_junk_raises_value_error(self):
        for junk in (None, "x", [], {"state": "OPEN"}, view("nope")):
            with self.assertRaises(ValueError):
                ci.read(junk)

    def test_AC_1_2_closed_or_cross_repo_is_reported(self):
        self.assertFalse(ci.read(view([run("a")], state="MERGED"))["open"])
        self.assertTrue(ci.read(view([run("a")], isCrossRepository=True))["cross"])

    def test_merged_is_reported_for_open_merged_and_closed(self):
        self.assertIn("mergedAt", ci.VIEW_FIELDS)
        r = ci.read(view([run("a")]))
        self.assertEqual((r["open"], r["merged"]), (True, False))
        r = ci.read(view([run("a")], state="MERGED", mergedAt="2026-11-29T10:00:00Z"))
        self.assertEqual((r["open"], r["merged"], r["merged_at"]), (False, True, "2026-11-29T10:00:00Z"))
        r = ci.read(view([run("a")], state="CLOSED", mergedAt=None))
        self.assertEqual((r["open"], r["merged"]), (False, False))


def at(entry, clock):
    return dict(entry, workflowName="greenlight", startedAt="2026-12-28T%sZ" % clock)


BOTH = ("gitleaks", "verify")


class RequiredTest(unittest.TestCase):
    """With required check names (the base branch's rules) green needs each one's newest run at the head to succeed."""

    def status(self, *checks, required=BOTH):
        return ci.read(view(list(checks)), required)["status"]

    def test_175f4879_no_checks_at_all_is_pending(self):
        self.assertEqual(self.status(), "pending")
        self.assertEqual(ci.read(view([]), BOTH)["waits"], ["gitleaks", "verify"])

    def test_175f4879_a_skipped_missing_or_neutral_required_check_is_pending(self):
        for checks in ([run("verify", "SKIPPED")], [run("verify", "NEUTRAL")], [],
                       [run("${{ matrix.check }}", "SKIPPED")]):
            st = ci.read(view([run("gitleaks")] + checks), BOTH)
            self.assertEqual((st["status"], st["waits"]), ("pending", ["verify"]))

    def test_175f4879_an_older_success_does_not_hide_a_queued_run(self):
        self.assertEqual(self.status(at(run("gitleaks"), "10:00:00"), at(run("verify"), "10:00:00"),
                                     at(run("verify", None, "QUEUED"), "10:05:00")), "pending")
        self.assertEqual(self.status(at(run("gitleaks"), "10:00:00"), at(run("verify"), "10:00:00"),
                                     dict(run("verify", None, "QUEUED"), workflowName="greenlight",
                                          startedAt="0001-01-01T00:00:00Z")), "pending")

    def test_175f4879_only_the_newest_run_of_a_name_counts(self):
        for old in ("CANCELLED", "FAILURE", "SKIPPED"):
            checks = [at(run("gitleaks"), "10:05:00"), at(run("verify"), "10:05:00"), at(run("verify", old), "10:00:00")]
            self.assertEqual(self.status(*checks), "green", old)
            self.assertEqual(self.status(*reversed(checks)), "green", old)
        self.assertEqual(self.status(at(run("gitleaks"), "10:00:00"), at(run("verify"), "10:00:00"),
                                     at(run("verify", "FAILURE"), "10:05:00")), "red")

    def test_175f4879_the_same_name_in_another_workflow_counts_too(self):
        other = dict(at(run("verify", "FAILURE"), "09:00:00"), workflowName="other")
        self.assertEqual(self.status(run("gitleaks"), at(run("verify"), "10:00:00"), other), "red")

    def test_175f4879_a_cancelled_check_that_is_not_required_is_not_red(self):
        self.assertEqual(self.status(run("gitleaks"), run("verify"), run("${{ matrix.check }}", "CANCELLED")), "green")
        self.assertEqual(self.status(run("gitleaks"), run("verify", "CANCELLED")), "red")
        self.assertEqual(self.status(run("gitleaks"), run("verify"), run("lint", "FAILURE")), "red")

    def test_175f4879_unreadable_rules_are_never_green(self):
        self.assertEqual(self.status(run("gitleaks"), run("verify"), required=None), "pending")
        self.assertEqual(self.status(run("verify", "FAILURE"), required=None), "red")

    def test_175f4879_without_required_checks_todays_rule_stays(self):
        self.assertEqual(self.status(required=()), "green")
        self.assertEqual(self.status(run("a"), run("b", "SKIPPED"), required=()), "green")
        self.assertEqual(self.status(at(run("a", "CANCELLED"), "10:00:00"), at(run("a"), "10:05:00"), required=()), "red")


RULES = [{"type": "deletion"},
         {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "verify"}]}},
         {"type": "required_status_checks", "parameters": {"required_status_checks": [{"context": "gitleaks"}]}}]
PR = "https://github.com/me/app/pull/80"


class ReadsTest(unittest.TestCase):
    """ci.Reads: one PR read with its base branch's required checks, the rules cached per repo and branch."""

    def setUp(self):
        self.calls, self.rules = [], (0, json.dumps(RULES))
        self.view = view([run("gitleaks"), run("verify")], baseRefName="release/1")

    def gh(self, argv):
        self.calls.append(argv)
        return self.rules if argv[0] == "api" else (0, json.dumps(self.view))

    def rule_reads(self):
        return [c[1] for c in self.calls if c[0] == "api"]

    def test_175f4879_names_come_from_the_base_branchs_rules(self):
        self.assertEqual(ci.Reads(self.gh).pr(PR)["status"], "green")
        self.assertEqual(self.rule_reads(), ["repos/me/app/rules/branches/release%2F1?per_page=100"])
        self.view["statusCheckRollup"].pop()
        self.assertEqual(ci.Reads(self.gh).pr(PR)["status"], "pending")

    def test_175f4879_the_rules_are_read_once_in_ten_minutes(self):
        from unittest import mock
        reads = ci.Reads(self.gh)
        with mock.patch("opsctl.ci.time.time", side_effect=lambda: self.now):
            for self.now in (1000, 1001, 1599):
                reads.pr(PR)
            self.assertEqual(len(self.rule_reads()), 1)
            self.now = 1601
            reads.pr(PR)
        self.assertEqual(len(self.rule_reads()), 2)

    def test_175f4879_a_failed_or_odd_rules_answer_is_not_green_and_is_read_again(self):
        for bad in ((1, "HTTP 502"), (0, "nope"), (0, "{}"), (0, '[{"type": "required_status_checks"}]')):
            self.rules, self.calls = bad, []
            cache = {}
            self.assertEqual(ci.Reads(self.gh, cache, 1000).pr(PR)["status"], "pending", bad)
            self.rules = (0, json.dumps(RULES))
            self.assertEqual(ci.Reads(self.gh, cache, 1060).pr(PR)["status"], "green", bad)

    def test_175f4879_while_the_rules_or_the_workflow_cannot_be_read_the_wait_grows_to_ten_minutes(self):
        for name in ("required", "waits_for_ready"):
            with self.subTest(name=name):
                cache, calls, said = {}, [], [(1, "HTTP 502")]

                def ask(now):
                    return getattr(ci.Reads(lambda argv: calls.append(argv) or said[0], cache, now), name)("me/app", "main")
                self.assertEqual({ask(now) for now in range(0, 86400, 60)}, {None})
                self.assertGreater(len(calls), 100)
                self.assertLessEqual(len(calls), 148)
                said[0] = (0, "[]")
                self.assertIsNotNone(ask(86400 + 600))
                said[0] = (1, "HTTP 502")
                self.assertIsNone(ask(86400 + 1200), "an old answer is not used")
                said[0] = (0, "[]")
                self.assertIsNotNone(ask(86400 + 1260), "the wait starts again at a minute")

    def test_175f4879_a_repo_without_rules_reads_as_before(self):
        self.rules, self.view["statusCheckRollup"] = (0, "[]"), []
        self.assertEqual(ci.Reads(self.gh).pr(PR)["status"], "green")

    def test_175f4879_without_required_checks_a_skipped_draft_run_is_green_only_where_drafts_are_tested(self):
        for checks in ([run("matrix.check", conclusion="SKIPPED")], []):
            self.view["statusCheckRollup"] = checks
            for workflow, status in (((0, "types: [ready_for_review]"), "pending"), ((1, "HTTP 502"), "pending"),
                                     ((0, "on: pull_request"), "green"), ((1, "HTTP 404"), "green")):
                with self.subTest(checks=len(checks), workflow=workflow):
                    st = ci.Reads(lambda argv: json.loads('[0, "[]"]') if "/rules/" in argv[1] else
                                  workflow if argv[0] == "api" else (0, json.dumps(self.view))).pr(PR)
                    self.assertEqual(st["status"], status)

    def test_175f4879_an_unreadable_pr_raises_with_the_reason(self):
        with self.assertRaisesRegex(ValueError, "rc 1: HTTP 404"):
            ci.Reads(lambda argv: (1, "HTTP 404")).pr(PR)


class SettingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.p = os.path.join(self.tmp.name, "settings.json")
        self.env = {"OPSCTL_SETTINGS": self.p, "HOME": self.tmp.name}

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, data):
        with open(self.p, "w") as f:
            json.dump(data, f)

    def test_AC_1_3_default_is_three(self):
        from opsctl import settings
        self.assertEqual(settings.load(self.env)["ci_fix_attempts"], 3)

    def test_AC_1_3_value_is_kept_and_checked(self):
        from opsctl import settings
        self.write({"ci_fix_attempts": 5})
        self.assertEqual(settings.load(self.env)["ci_fix_attempts"], 5)
        for bad in (0, 11, "3", True, None):
            self.write({"ci_fix_attempts": bad})
            with self.assertRaises(settings.SettingsError, msg=repr(bad)):
                settings.load(self.env)

    def test_AC_1_3_save_accepts_it(self):
        from opsctl import settings
        self.assertEqual(settings.save(self.env, ci_fix_attempts=2)["ci_fix_attempts"], 2)


if __name__ == "__main__":
    unittest.main()


class GhTextTest(unittest.TestCase):
    def call(self, rc, out, err):
        import subprocess
        run = lambda *a, **k: subprocess.CompletedProcess(a, rc, out, err)
        gh = ci.Gh(type("G", (), {"env_for": lambda s, repo, env: (None, {})})(), {}, run=run)
        return gh("me/app", ["pr", "ready"])

    def test_failure_gives_stderr_on_one_line(self):
        self.assertEqual(self.call(1, "", "HTTP 422: merge conflict\n"), (1, "HTTP 422: merge conflict"))

    def test_failure_cuts_to_300_and_falls_back_to_stdout(self):
        self.assertEqual(self.call(1, "", "x " * 400)[1], ("x " * 150))
        self.assertEqual(self.call(1, "from stdout", ""), (1, "from stdout"))

    def test_success_keeps_stdout_exactly(self):
        self.assertEqual(self.call(0, '{"a":1}', "warn"), (0, '{"a":1}'))
