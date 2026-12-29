"""The listener starts QA Kevin on a parked job's QA request and resumes the Builder with his verdict."""
import io
import os
import re

from opsctl import agents, jobcli, qa, watchdog
from opsctl.hub import HubError
from opsctl.listen.common import MODE_WAIT_MAX
from opsctl.listen.project_scribe import FULL_EVERY
from tests.fakes import FakeHandle, agent_of
from tests.test_ci_watch import GREEN, HEAD, URL
from tests.test_gate import proof_file
from tests.test_merge import MergeCase

RESULTS = "$ bash scripts/verify.sh\nRan 12 tests\nOK"
FINDINGS = "- app/x.py:3: the token is logged; drop it"


class KevinCase(MergeCase):
    qa_passed = ()

    def setUp(self):
        super().setUp()
        self.settings = os.path.join(self.sd, "conf", "settings.json")
        self.L = self.make(systemctl=self.sc, device="me@pc", env={"PATH": "/bin", "OPSCTL_SETTINGS": self.settings})

    def requested(self):
        """A work-lane job in review, its Builder ended after `opsctl job qa-request` at HEAD."""
        jid = self.review_job(GREEN, isDraft=True)
        self.run_for(30)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        d = os.path.join(self.sd, "qa", jid)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "%s.md" % HEAD), "w") as f:
            f.write(RESULTS)
        self.hub.progress(jid, qa.request_entry(URL, HEAD))
        return jid

    def launched(self, agent):
        return [c for c, e in self.launcher.launched if agent_of(c) == agent]

    def verdict(self, jid, v):
        """QA Kevin records his verdict through opsctl job qa, as he would."""
        with open(os.path.join(self.sd, "findings.md"), "w") as f:
            f.write(FINDINGS)
        out = io.StringIO()
        env = {"OPSCTL_ROLE": "qa-kevin", "OPSCTL_JOB_ID": jid, "OPSCTL_STATE_DIR": self.sd,
               "OPSCTL_SETTINGS": self.settings}
        rc = jobcli.main(["qa", "--verdict", v, "--pr", URL, "--sha", HEAD, "--findings-file",
                          os.path.join(self.sd, "findings.md"), "--proof-file", proof_file(self.sd)], env=env, hub=self.hub, out=out,
                         gh=lambda a: self.gh("me/app", a))
        self.assertEqual(rc, 0, out.getvalue())
        for h in self.L.aux_handles.values():
            h.kill()


class LaunchTest(KevinCase):
    def test_AC_6_1_one_poll_starts_kevin_once_with_the_results(self):
        ctx = os.path.join(os.path.dirname(self.settings), "context")
        os.makedirs(ctx)
        with open(os.path.join(ctx, "rules.md"), "w") as f:
            f.write("Never log tokens.")
        jid = self.requested()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=960))
        self.run_for(300)
        kevin = self.launched("qa-kevin")
        self.assertEqual(len(kevin), 1)
        argv = kevin[0].argv
        self.assertEqual(argv[argv.index("--model") + 1], "opus")
        block = re.search(r"<<<data:test-results:(\w+)>>>\n(.*?)\n<<<end:\1>>>", kevin[0].stdin, re.S)
        self.assertEqual(block.group(2), RESULTS)
        self.assertIn("<<<data:context:rules.md:", kevin[0].stdin)
        self.assertIn("Never log tokens.", kevin[0].stdin)
        self.assertIn(URL, kevin[0].stdin)
        self.assertIn(HEAD, kevin[0].stdin)
        self.assertEqual(self.launcher.launched[-1][1]["OPSCTL_ROLE"], "qa-kevin")
        self.assertIn("%s:qa-kevin" % jid, self.L.aux)

    def test_AC_6_1_no_request_no_kevin(self):
        self.review_job(GREEN, isDraft=True)
        self.run_for(300)
        self.assertEqual(self.launched("qa-kevin"), [])

    def test_AC_6_1_missing_context_folder_is_said(self):
        self.requested()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=960))
        self.run_for(60)
        self.assertIn("is missing or empty", self.launched("qa-kevin")[0].stdin)

    def test_AC_6_4_after_aux_tries_one_helpmee(self):
        jid = self.requested()
        self.launcher.add(FakeHandle(ticks=2, pid=961), FakeHandle(ticks=2, pid=962))
        self.run_for(900)
        self.assertEqual(len(self.launched("qa-kevin")), 2)
        flags = self.flags(jid, "helpmee")
        self.assertEqual(len(flags), 1, flags)
        self.assertIn("QA Kevin", flags[0]["reason"])


class ManagedTest(KevinCase):
    """A job of an AI-managed project gets QA Kevin only when a PR is risky."""

    def project(self, jid, mode="managed"):
        pid = self.w.create_project(self.lane, "Big", ["me/app"], doc="d", doc_version=1)
        self.w.projects[pid]["mode"] = mode
        self.w.jobs[jid]["project_id"] = pid
        return pid

    def kevins(self, files, mode="managed"):
        self.gh.repo.files = files
        self.project(self.requested(), mode)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=960))
        self.run_for(300)
        return len(self.launched("qa-kevin"))

    def test_a_requested_risky_pr_gets_him(self):
        self.assertEqual(self.kevins(["src/lib/auth/session.ts"]), 1)

    def test_unreadable_files_get_him(self):
        self.assertEqual(self.kevins(False), 1)

    def test_a_harmless_pr_does_not(self):
        self.assertEqual(self.kevins(["docs/a.md"]), 0)

    def test_a_classic_project_gets_him_and_no_file_list_is_read(self):
        self.assertEqual(self.kevins(["docs/a.md"], "classic"), 1)
        self.assertFalse([r for r in self.gh.repo.reads if "/files" in r])

    def test_the_project_mode_is_not_read_on_every_poll(self):
        self.kevins(["src/lib/auth/session.ts"])
        self.hub.calls.clear()
        self.run_for(300)
        self.assertLessEqual(len([c for c in self.hub.calls if c[0] in ("get_project", "board")]), 1)

    def held(self, state, secs):
        """The project reads, full and small, of a review job that waits for secs, on a hub whose project rows say what
        changed (v3.34)."""
        jid = self.requested()
        pid = self.project(jid)
        self.w.projects[pid]["state"] = state
        rows, self.gh.repo.files = self.hub.list_projects, ["docs/a.md"]
        self.hub.list_projects = lambda **kw: [dict(p, change_seq=1) for p in rows(**kw)]
        self.hub.calls.clear()
        self.run_for(secs)
        return [len([c for c in self.hub.calls if c[0] == kind]) for kind in ("get_project", "board")]

    def test_the_mode_of_an_active_project_comes_from_the_project_poll(self):
        full, small = self.held("active", 7200)
        self.assertLessEqual(full, 7200 // FULL_EVERY + 1)
        self.assertLessEqual(small, 1, "only until the next poll lists it")

    def test_the_mode_of_a_project_the_poll_does_not_list_is_a_small_read_every_ten_minutes(self):
        full, small = self.held("done", 7200)
        self.assertEqual(full, 0)
        self.assertIn(small, range(2, 7200 // MODE_WAIT_MAX + 2))

    def test_a_project_planned_again_and_made_classic_gets_him(self):
        self.held("planning", 300)
        self.assertEqual(self.launched("qa-kevin"), [])
        for p in self.w.projects.values():
            p["mode"] = "classic"
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=960))
        self.run_for(MODE_WAIT_MAX + 60)
        self.assertEqual(len(self.launched("qa-kevin")), 1)

    def test_a_failed_mode_read_waits_longer_each_time(self):
        reads = []

        def broken(pid):
            reads.append(pid)
            raise HubError("down", 503)
        self.hub.board = broken
        for now in range(0, 86400, 60):
            self.assertFalse(self.L._is_managed({"id": "j", "project_id": "p"}, now))
        self.assertGreater(len(reads), 100)
        self.assertLessEqual(len(reads), 148)

    def start(self, mode="managed", handoff="# H"):
        pid = self.w.create_project(self.lane, "Big", ["me/app"], doc="d", doc_version=1)
        self.w.projects[pid]["mode"] = mode
        jid = self.approved(project_id=pid, project_role="section", section_key="a")
        self.w.jobs[jid]["handoff"] = handoff
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=970))
        self.run_for(5)
        return self.launcher.launched[0][0]

    def test_before_a_pr_the_builder_is_told_that_it_depends_on_risk_and_never_merges_by_hand(self):
        cmd = self.start()
        self.assertIn("QA Kevin: depends on risk", cmd.stdin)
        self.assertIn("opsctl job done", cmd.stdin)
        self.assertTrue(set(agents.MERGE_DENY) <= set(cmd.argv))

    def test_a_job_its_handoff_calls_risky_is_told_he_is_required(self):
        self.assertIn("QA Kevin: required", self.start(handoff="Risky: yes (sends mail)").stdin)

    def test_a_classic_project_job_is_told_as_before(self):
        self.assertIn("QA Kevin: required", self.start("classic").stdin)


class ResumeTest(KevinCase):
    def test_AC_6_2_fail_resumes_the_builder_with_the_findings(self):
        jid = self.requested()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=960))
        self.run_for(60)
        self.verdict(jid, "FAIL")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=970))
        self.run_for(60)
        builder = self.launched("ops-builder")
        self.assertEqual(len(builder), 2)
        self.assertIn("QA Kevin failed", builder[-1].stdin)
        block = re.search(r"<<<data:qa-findings:(\w+)>>>\n(.*?)\n<<<end:\1>>>", builder[-1].stdin, re.S)
        self.assertIn(FINDINGS, block.group(2))
        self.assertEqual(len(self.launched("qa-kevin")), 1)

    def test_AC_6_3_pass_resumes_the_builder_to_finish(self):
        jid = self.requested()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=960))
        self.run_for(60)
        self.verdict(jid, "PASS")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=970))
        self.run_for(60)
        builder = self.launched("ops-builder")
        self.assertIn("opsctl job done --pr %s" % URL, builder[-1].stdin)
        self.assertEqual(len(self.launched("qa-kevin")), 1)


class RerequestTest(KevinCase):
    def test_40af147b_rerequest_same_sha_starts_kevin_again(self):
        jid = self.requested()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=960))
        self.run_for(60)
        self.verdict(jid, "FAIL")
        self.launcher.add(FakeHandle(ticks=1, pid=970))
        self.run_for(60)
        self.hub.progress(jid, qa.request_entry(URL, HEAD))
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=980))
        self.run_for(60)
        self.assertEqual(len(self.launched("qa-kevin")), 2)


    def test_40af147b_rerequest_after_exhausted_tries_gets_fresh_budget(self):
        jid = self.requested()
        self.launcher.add(FakeHandle(ticks=2, pid=961), FakeHandle(ticks=2, pid=962))
        self.run_for(900)
        self.assertEqual(len(self.launched("qa-kevin")), 2)
        self.assertEqual(len(self.flags(jid, "helpmee")), 1)
        self.w.flags[:] = [f for f in self.w.flags if f["kind"] != "helpmee"]
        self.hub.progress(jid, qa.verdict_entry("FAIL", URL, HEAD))
        self.hub.progress(jid, qa.request_entry(URL, HEAD))
        self.launcher.add(FakeHandle(ticks=2, pid=980), FakeHandle(ticks=2, pid=981), FakeHandle(ticks=2, pid=982))
        self.run_for(900)
        self.assertEqual(len(self.launched("qa-kevin")), 4)
        self.assertEqual(len(self.flags(jid, "helpmee")), 1)


class WatchdogTest(KevinCase):
    def test_AC_6_5_a_dead_builder_slot_is_not_stalled_while_kevin_runs(self):
        job = {"id": "j1", "state": "review", "flags": [], "questions": []}
        slot = {"role": "builder", "state": "dead", "dead_at": 0}
        aux = {"j1:qa-kevin": {"job_id": "j1", "role": "qa-kevin"}}
        self.assertIsNone(watchdog.verdict(job, slot, aux, 3600, os.path.getmtime))
        self.assertIsNotNone(watchdog.verdict(job, slot, {}, 3600, os.path.getmtime))
