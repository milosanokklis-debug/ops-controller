"""auditors-controller step 1: the hub client's /admin calls for the auditors (contract v3.42), the `auditor` run
role, and the in-memory hub's audit routes."""
import json
import unittest

from opsctl import hub as hubmod, runs
from opsctl.hub import HubError
from tests.fakes import FakeHubCli, tmpdir
from tests.memhub3 import World


class CliAuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.fake = FakeHubCli(self.tmp.name)
        self.hub = hubmod.CliHub(cli="ops-hub", env=self.fake.env)

    def sent(self):
        return [(c[1], c[2], json.loads(c[3]) if len(c) > 3 else None) for c in self.fake.calls()]

    def test_post_finding_returns_the_409_duplicate_status(self):
        self.fake.respond("POST", "/admin/findings", [409, {"error": "duplicate"}])
        body = {"auditor": "agent-audit", "target": "agents/builder.md", "kind": "cost", "fingerprint": "fp1",
                "summary": "s"}
        status, data = self.hub.post_finding(body)
        self.assertEqual((status, data), (409, {"error": "duplicate"}))
        self.assertEqual(self.sent(), [("POST", "/admin/findings", body)])

    def test_post_finding_other_errors_raise(self):
        self.fake.respond("POST", "/admin/findings", [422, {"error": "bad_body"}])
        with self.assertRaises(HubError) as e:
            self.hub.post_finding({"auditor": "agent-audit"})
        self.assertEqual(e.exception.status, 422)

    def test_read_routes_quote_their_query(self):
        self.fake.respond("GET", "/admin/findings?target=agents%2Fbuilder.md&auditor=agent-audit",
                          [200, {"findings": [], "target_notes": [{"text": "[nothing to do] ok"}]}])
        got = self.hub.findings(target="agents/builder.md", auditor="agent-audit")
        self.assertEqual(got["target_notes"], [{"text": "[nothing to do] ok"}])
        self.fake.respond("GET", "/admin/usage?by=agent&range=30d", [200, {"totals": {}, "rows": [{"key": "x"}]}])
        self.assertEqual(self.hub.admin_usage("agent")["rows"], [{"key": "x"}])
        self.fake.respond("GET", "/admin/auditors", [200, {"kill_switch": False, "auditors": []}])
        self.assertEqual(self.hub.auditors(), {"kill_switch": False, "auditors": []})

    def test_spawn_fix_and_target_note(self):
        self.fake.respond("POST", "/admin/findings/F1/fix", [201, {"finding": {}, "job": {"id": "j9"}}])
        self.assertEqual(self.hub.spawn_fix("F1", {"repo": "me/r"})["job"]["id"], "j9")
        self.fake.respond("POST", "/admin/findings/F1/fix", [403, {"error": "not_hub_repo"}])
        with self.assertRaises(HubError) as e:
            self.hub.spawn_fix("F1", {"repo": "me/r"})
        self.assertEqual(e.exception.status, 403)
        self.hub.post_target_note("hub-audit", "ops-hub:loops", "[fixed] t")
        self.assertEqual(self.sent()[-1], ("POST", "/admin/target-notes",
                                           {"auditor": "hub-audit", "target": "ops-hub:loops", "text": "[fixed] t"}))

    def test_post_selftest_and_dry_run_fix(self):
        self.fake.respond("POST", "/admin/auditors/hub-audit/selftest", [200, {"key": "hub-audit"}])
        self.hub.post_selftest("hub-audit", True, {"files_hash": "h1"})
        self.assertEqual(self.sent()[-1], ("POST", "/admin/auditors/hub-audit/selftest",
                                           {"passed": True, "details": {"files_hash": "h1"}}))
        with self.assertRaises(ValueError):
            self.hub.post_selftest("other", True, {})
        self.fake.respond("POST", "/admin/findings/selftest/fix", [200, {"dry_run": True, "job": {}}])
        self.hub.spawn_fix("selftest", {"repo": "me/r"}, dry_run=True)
        self.assertEqual(self.sent()[-1], ("POST", "/admin/findings/selftest/fix", {"repo": "me/r", "dry_run": True}))


class MemAuditTest(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.hub = self.w.device("d1", "hub")
        self.body = {"auditor": "agent-audit", "target": "agents/builder.md", "kind": "cost", "fingerprint": "fp1",
                     "summary": "too long", "proof": [{"kind": "ref", "ref": "agents/builder.md:1"}]}

    def test_duplicate_of_a_fixing_finding_is_409(self):
        status, f = self.hub.post_finding(self.body)
        self.assertEqual(status, 201)
        self.assertEqual(self.hub.post_finding(self.body)[0], 200)  # open, no fix job yet: the same finding
        got = self.hub.spawn_fix(f["id"], {"repo": "me/ops-controller", "title": "T", "prompt": "T",
                                           "handoff": "# H", "agent": "ops-builder", "tier": "sonnet"})
        self.assertEqual(self.w.jobs[got["job"]["id"]]["state"], "approved")
        self.assertEqual(self.hub.post_finding(self.body), (409, {"error": "duplicate"}))

    def test_selftest_and_dry_run_fix_store_nothing_but_the_selftest(self):
        body = {"repo": "me/ops-controller", "title": "T", "prompt": "T", "handoff": "# H", "agent": "ops-builder",
                "tier": "sonnet"}
        jobs = dict(self.w.jobs)
        got = self.hub.spawn_fix("selftest", body, dry_run=True)
        self.assertEqual((got["dry_run"], got["job"]["repo"]), (True, "me/ops-controller"))
        self.assertEqual((self.w.jobs, self.w.findings), (jobs, []))
        self.hub.post_selftest("agent-audit", False, {"files_hash": "h"})
        self.assertEqual(self.w.selftests, [("agent-audit", False, {"files_hash": "h"})])
        sts = {a["key"]: a["selftest"] for a in self.hub.auditors()["auditors"]}
        self.assertEqual(sts["agent-audit"]["state"], "failed")
        self.assertEqual(sts["agent-audit"]["details"], {"files_hash": "h"})
        self.assertEqual(sts["hub-audit"], {"state": None, "at": None, "details": None})
        self.assertIn("lane-sweep", sts)

    def test_findings_return_the_target_notes(self):
        self.hub.post_target_note("agent-audit", "agents/builder.md", "[nothing to do] fine")
        self.hub.post_target_note("agent-audit", "agents/qa-kevin.md", "[fixed] other")
        got = self.hub.findings(target="agents/builder.md", auditor="agent-audit")
        self.assertEqual([n["text"] for n in got["target_notes"]], ["[nothing to do] fine"])

    def test_audit_claim_takes_only_audit_jobs(self):
        a = self.w.create_job("hub", "me/ops-controller", "Audit cycle: agent-audit", "p", auditor="agent-audit",
                              agent="agent-audit", tier="opus")
        b = self.w.create_job("hub", "me/other", "B", "p", agent="ops-builder", tier="sonnet")
        for j in (a, b):
            self.w.jobs[j]["state"] = "approved"
        self.assertEqual(self.hub.claim_stage("approved")["id"], b)
        self.assertEqual(self.hub.claim_stage("audit")["id"], a)
        self.assertEqual(self.w.jobs[a]["state"], "building")


class RunRoleTest(unittest.TestCase):
    def test_auditor_is_a_run_role(self):
        self.assertIn("auditor", runs.ROLES)


if __name__ == "__main__":
    unittest.main()
