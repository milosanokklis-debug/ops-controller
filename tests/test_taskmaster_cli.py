"""`opsctl job check-result|check-fix|check-site`: the Taskmaster's own commands (opsctl/jobcli.py)."""
import io
import json
import os
import unittest
from unittest import mock

from opsctl import checksite, jobcli
from tests.fakes import tmpdir
from tests.memhub3 import World

SHA = "a" * 40
TOKEN = "ghp_" + "x" * 36


def item(**kw):
    return dict({"title": "The button adds a row", "kind": "e2e", "status": "pass", "where": "live",
                 "proof": [{"kind": "cmd", "command": "opsctl status", "exit": 0, "excerpt": "ok"}]}, **kw)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tmpdir()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.w = World()
        self.hub = self.w.device("d1", "personal")
        self.jid = self.w.create_job("personal", "me/app", "Add a button", "Add it", state="done", handoff="Done when: ...")
        self.w.queue_check(self.jid)
        self.check = self.hub.claim_check(True)

    def file(self, name, data):
        p = os.path.join(self.dir, name)
        with open(p, "w") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))
        return p

    def run_(self, *argv, role="taskmaster", **env):
        e = {"OPSCTL_JOB_ID": self.jid, "OPSCTL_ROLE": role, "OPSCTL_STATE_DIR": self.dir,
             "OPSCTL_SETTINGS": os.path.join(self.dir, "settings.json"), "OPSCTL_CHECK_ID": self.check["id"],
             "OPSCTL_CHECK_TOKEN": self.check["token"], "OPSCTL_CHECK_VERSIONS": json.dumps({"me/app": SHA}),
             "OPSCTL_CHECK_NOT_READY": "[]", **env}
        e = {k: v for k, v in e.items() if v is not None}
        out = io.StringIO()
        return jobcli.main(list(argv), env=e, hub=self.hub, out=out), out.getvalue()

    def result(self, outcome, items, *more, cleaned="yes", **kw):
        return self.run_("check-result", "--outcome", outcome, "--items-file", self.file("items.json", items),
                         "--cleaned-up", cleaned, *more, **kw)

    def fix(self, *more, **kw):
        return self.run_("check-fix", "--fingerprint", "button-dead", "--title", "The button does nothing",
                         "--evidence-file", self.file("e.md", "clicked, no row; token=%s" % TOKEN),
                         "--fix-file", self.file("f.md", "a click adds a row"), "--repo", "me/app", *more, **kw)

    def state(self):
        return self.hub.job_check(self.jid)["current"]


class RoleTest(Case):
    def test_every_other_role_is_refused_and_nothing_is_sent(self):
        for role in ("builder", "steven", "devops", "qa-kevin", "auditor", "qualifier"):
            with self.subTest(role=role):
                for rc, out in (self.result("confirmed", [item()], role=role), self.fix(role=role),
                                self.run_("check-site", "start", role=role)):
                    self.assertEqual(rc, 2)
                    self.assertIn("may not run", out)
        self.assertEqual((self.state()["state"], self.w.check_fixes), ("checking", []))

    def test_the_taskmaster_runs_no_command_of_a_builder(self):
        for argv in (("done",), ("progress", "--text", "x"), ("repo-create", "--name", "x")):
            self.assertEqual(self.run_(*argv)[0], 2, argv)
        self.assertEqual(self.run_("show")[0], 0)

    def test_a_run_without_a_claimed_check_is_refused(self):
        rc, out = self.result("confirmed", [item()], OPSCTL_CHECK_TOKEN="")
        self.assertEqual(rc, 2)
        self.assertIn("no check", out)


class ResultTest(Case):
    def test_records_the_outcome_with_the_tested_versions_and_evidence(self):
        rc, out = self.result("confirmed", [item()])
        self.assertEqual(rc, 0, out)
        c = self.state()
        self.assertEqual((c["state"], c["outcome"], c["versions"]), ("settled", "confirmed", {"me/app": SHA}))
        self.assertEqual(c["items"][0]["proof"][0]["command"], "opsctl status")
        self.assertNotIn(self.check["token"], out)

    def test_the_hubs_refusal_is_shown_and_the_check_stays_open(self):
        rc, out = self.result("confirmed", [item(status="fail")])
        self.assertEqual(rc, 1)
        self.assertIn("not confirmed", out)
        self.assertEqual(self.state()["state"], "checking")
        self.assertEqual(self.result("confirmed", [item()], cleaned="no")[0], 1)

    def test_a_bad_proof_names_the_item_and_sends_nothing(self):
        for bad, want in ((item(proof=[{"kind": "cmd", "command": "x"}]), "missing exit"), (item(proof="ran it"), "list"),
                          ("text", "object")):
            rc, out = self.result("cannot_verify", [item(), bad], "--reason", "r")
            self.assertEqual(rc, 2)
            self.assertIn("item 2", out)
            self.assertIn(want, out)
        self.assertEqual(self.state()["state"], "checking")

    def test_a_token_in_the_evidence_or_the_reason_is_never_sent(self):
        proof = [{"kind": "cmd", "command": "x " + TOKEN, "exit": 0, "excerpt": "got " + TOKEN}]
        self.assertEqual(self.result("cannot_verify", [item(proof=proof)], "--reason", "saw " + TOKEN)[0], 0)
        self.assertNotIn(TOKEN, json.dumps(self.state()))
        self.assertIn("[redacted]", self.state()["reason"])

    def test_confirmed_is_refused_while_the_job_is_not_ready(self):
        url = "https://github.com/me/app/pull/1"
        for why in (url + " is merged as abc but not live: def runs", url + " cannot be read (HTTP 502)"):
            with self.subTest(why=why):
                rc, out = self.result("confirmed", [item()], OPSCTL_CHECK_NOT_READY=json.dumps([why]))
                self.assertEqual(rc, 2, out)
                self.assertIn(why, out)
                self.assertIn("cannot_verify", out)
                self.assertEqual(self.state()["state"], "checking")
        rc, out = self.result("cannot_verify", [item()], "--reason", why, OPSCTL_CHECK_NOT_READY=json.dumps([why]))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.state()["outcome"], "cannot_verify")

    def test_confirmed_is_refused_when_the_readiness_is_unknown(self):
        for bad in (None, "", "not json", "{}", "null", '""', "0"):
            with self.subTest(value=bad):
                rc, out = self.result("confirmed", [item()], OPSCTL_CHECK_NOT_READY=bad)
                self.assertEqual(rc, 2, out)
                self.assertIn("cannot_verify", out)
                self.assertEqual(self.state()["state"], "checking")


class FixTest(Case):
    def test_files_a_fix_job_without_the_secret_and_then_problems_is_accepted(self):
        self.assertEqual(self.result("problems", [item(status="fail")])[0], 1)
        rc, out = self.fix()
        self.assertEqual(rc, 0, out)
        fix = self.w.jobs[self.w.check_fixes[0]["fix_job_id"]]
        self.assertIn(fix["id"], out)
        self.assertEqual((fix["repo"], fix["title"]), ("me/app", "The button does nothing"))
        self.assertIn("a click adds a row", fix["prompt"])
        self.assertNotIn(TOKEN, fix["prompt"])
        self.assertEqual(self.result("problems", [item(status="fail")])[0], 0)

    def test_links_an_open_job_that_covers_it(self):
        other = self.w.create_job("personal", "me/app", "Fix the button", "x")
        n = len(self.w.jobs)
        rc, out = self.fix("--existing-job", other)
        self.assertEqual((rc, len(self.w.jobs)), (0, n), out)
        self.assertIn("linked", out)

    def test_after_two_fix_rounds_it_says_the_owner_decides(self):
        with mock.patch.object(self.hub, "fix_check", return_value={"linked": False, "todo": {"id": "o1"}}):
            rc, out = self.fix()
        self.assertEqual(rc, 0)
        self.assertIn("waits_owner", out)

    def test_a_bad_fingerprint_is_refused(self):
        self.assertEqual(self.run_("check-fix", "--fingerprint", "no spaces!", "--title", "t", "--evidence-file",
                                   self.file("e", "x"), "--fix-file", self.file("f", "x"), "--repo", "me/app")[0], 2)
        self.assertEqual(self.w.check_fixes, [])


class SiteTest(Case):
    def test_start_prints_the_address_and_stop_removes_the_copy(self):
        with mock.patch.object(checksite, "start", return_value="http://localhost:4321") as start:
            rc, out = self.run_("check-site", "start")
        self.assertEqual((rc, start.call_args.args[0]), (0, self.jid))
        self.assertIn("http://localhost:4321", out)
        self.assertIn("copy", out)
        with mock.patch.object(checksite, "stop") as stop:
            self.assertEqual(self.run_("check-site", "stop")[0], 0)
        self.assertEqual(stop.call_args.args[0], self.jid)

    def test_a_copy_that_cannot_start_says_what_to_record(self):
        with mock.patch.object(checksite, "start", side_effect=checksite.SiteError("docker is not available")):
            rc, out = self.run_("check-site", "start")
        self.assertEqual(rc, 1)
        self.assertIn("docker is not available", out)
        self.assertIn("skip", out)


if __name__ == "__main__":
    unittest.main()
