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
        self.assertEqual(self.call(1, "", "x " * 400)[1], ("x " * 150).strip())
        self.assertEqual(self.call(1, "from stdout", ""), (1, "from stdout"))

    def test_success_keeps_stdout_exactly(self):
        self.assertEqual(self.call(0, '{"a":1}', "warn"), (0, '{"a":1}'))
