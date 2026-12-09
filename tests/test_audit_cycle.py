"""auditors-controller step 5: a hub-lane listener claims an audit job and runs it target by target, one fresh
session each, with the target's memory; it pauses under the usage hold and resumes at the same target."""
import io
import json
import os
import unittest

from opsctl import jobcli, listener, selftest, workspace
from opsctl.hub import HubError
from tests.fakes import tmpdir
from tests.memhub3 import World

T0 = 1795640000
SIDS = ["22222222-2222-4222-8222-%012d" % i for i in range(1, 50)]
TARGETS = ["agents/a.md", "agents/b.md", "agents/c.md"]


class Session:
    """A fake claude: after `ticks` polls it runs `act(env)` once (opsctl job calls), then exits 0."""

    def __init__(self, env, act, ticks, pid):
        self.env, self.act, self.ticks, self.pid, self.out_path = env, act, ticks, pid, None
        self.done = False

    def poll(self):
        if self.ticks > 0:
            self.ticks -= 1
            return None
        if not self.done:
            self.done = True
            self.act(self.env)
        return 0

    def kill(self):
        self.done = True


class Launcher:
    def __init__(self, case):
        self.case, self.launched = case, []

    def launch(self, cmd, env):
        self.launched.append((cmd, env))
        act = self.case.acts.pop(0) if self.case.acts else self.case.note("nothing")
        return Session(env, act, 2, 500 + len(self.launched))


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.sd = os.path.join(self.tmp.name, "state")
        self.repo = os.path.join(self.tmp.name, "audit", "ops-controller")
        for t in TARGETS:
            os.makedirs(os.path.dirname(os.path.join(self.repo, t)), exist_ok=True)
            with open(os.path.join(self.repo, t), "w") as f:
                f.write("---\nname: %s\n---\nbody of %s\n" % (os.path.basename(t)[:-3], t))
        self.w = World(now=T0)
        for k in ("agent-audit", "hub-audit"):  # self-tested at these files: no self-test before the cycle
            self.w.selftests.append((k, True, {"files_hash": selftest.files_hash(k)}))
        self.hub = self.w.device("d1", "hub")
        self.launcher = Launcher(self)
        self.acts = []
        self.sids = iter(SIDS)
        self.alive = {}
        self.jid = self.w.create_job("hub", "me/ops-controller", "Audit cycle: agent-audit", "Audit cycle",
                                     auditor="agent-audit", agent="agent-audit", tier="opus", mode="light")
        self.w.jobs[self.jid]["state"] = "approved"
        self.L = self.make()

    def make(self):  # max_builds=0: no Builder takes the fix jobs, and the audit cycle runs outside the build slots
        return listener.Listener(hub=self.hub, launcher=self.launcher, state_dir=self.sd, lane="hub", max_builds=0,
                                 env={"PATH": "/bin"}, prepare=self.prepare, new_sid=lambda: next(self.sids),
                                 pid_alive=lambda pid, sid: self.alive.get(pid, False), log=lambda m: None,
                                 disk_free=lambda: 50.0, session_exists=lambda cwd, sid: True)

    def prepare(self, job, role):
        self.assertEqual(role, "auditor")
        d = os.path.dirname(self.repo)
        return d, {"OPSCTL_WORKTREES": json.dumps({"me/ops-controller": self.repo})}

    def run_for(self, secs, L=None):
        L = L or self.L
        t0 = self.w.now
        for t in range(int(t0), int(t0) + secs):
            self.w.tick(t)
            L.tick(t)
        self.w.tick(int(t0) + secs)

    def cli(self, env, *argv):
        out = io.StringIO()
        rc = jobcli.main(list(argv), env=env, hub=self.hub, out=out)
        return rc, out.getvalue()

    def note(self, outcome):
        return lambda env: self.cli(env, "target-note", "--outcome", outcome, "--text", "t")

    def targets_run(self):
        return [env["OPSCTL_AUDIT_TARGET"] for _, env in self.launcher.launched if "OPSCTL_AUDIT_TARGET" in env]

    def job(self):
        return self.w.jobs[self.jid]


class CycleTest(Case):
    def test_one_fresh_session_per_target_in_order_and_done(self):
        self.run_for(600)
        self.assertEqual(self.targets_run(), TARGETS)
        sids = []
        for cmd, env in self.launcher.launched:
            self.assertNotIn("--resume", cmd.argv)
            self.assertEqual(cmd.argv[cmd.argv.index("--agent") + 1], "agent-audit")
            self.assertEqual(env["OPSCTL_ROLE"], "auditor")
            sids.append(cmd.argv[cmd.argv.index("--session-id") + 1])
        self.assertEqual(len(set(sids)), 3)
        self.assertEqual(self.job()["state"], "done")
        for t in TARGETS:
            self.assertIn("%s: nothing" % t, self.job()["note"])
        texts = [p["text"] for p in self.w.progress]
        self.assertIn("target 2/3: agents/b.md", texts)
        self.assertIsNone(self.L.audit)

    def test_each_prompt_holds_its_targets_memory(self):
        self.w.target_notes.append({"id": "n0", "auditor": "agent-audit", "target": "agents/b.md",
                                    "text": "MEMORY-OF-B", "actor": "x"})
        self.run_for(600)
        prompts = [cmd.stdin for cmd, _ in self.launcher.launched]
        self.assertIn("MEMORY-OF-B", prompts[1])
        self.assertNotIn("MEMORY-OF-B", prompts[0] + prompts[2])
        self.assertIn("body of agents/b.md", prompts[1])
        self.assertIn(("findings", "agents/b.md", "agent-audit"), self.hub.calls)

    def test_duplicate_finding_is_skipped_and_spawn_fix_leaves_an_approved_job(self):
        got = {}

        def first(env):
            got["a"] = self.cli(env, "finding", "--kind", "cost", "--fingerprint", "fp", "--summary", "s")
            fid = self.w.findings[0]["id"]
            h = os.path.join(self.tmp.name, "h.md")
            with open(h, "w") as f:
                f.write("# Fix it")
            got["fix"] = self.cli(env, "spawn-fix", "--finding", fid, "--handoff-file", h, "--title", "Fix",
                                  "--agent", "ops-builder", "--tier", "sonnet", "--mode", "light")
            self.note("fixed")(env)

        def second(env):
            got["dup"] = self.cli(env, "finding", "--kind", "cost", "--fingerprint", "fp", "--summary", "s")
            self.note("nothing")(env)

        self.acts = [first, second]
        self.run_for(600)
        self.assertEqual(got["fix"][0], 0, got)
        fix = self.w.jobs[self.w.findings[0]["fix_job_id"]]
        self.assertEqual((fix["state"], fix["handoff"]), ("approved", "# Fix it"))
        self.assertEqual(got["dup"], (0, "duplicate: skipped\n"))
        self.assertEqual(self.targets_run(), TARGETS)
        self.assertEqual(self.job()["state"], "done")
        self.assertIn("agents/a.md: fixed", self.job()["note"])

    def test_no_outcome_runs_the_target_once_more_then_failed(self):
        self.acts = [lambda env: None, lambda env: None]
        self.run_for(900)
        self.assertEqual(self.targets_run(), [TARGETS[0]] + TARGETS)
        self.assertIn("agents/a.md: failed", self.job()["note"])
        self.assertEqual(self.job()["state"], "done")

    def test_kill_switch_stops_the_cycle(self):
        def first(env):
            self.w.kill_switch = True
            self.note("nothing")(env)

        self.acts = [first]
        self.run_for(600)
        self.assertEqual(self.targets_run(), [TARGETS[0]])
        self.assertEqual(self.job()["state"], "done")
        self.assertIn("kill switch", self.job()["note"])

    def test_a_cycle_that_cannot_start_fails_the_job_and_removes_its_clones(self):
        self.w.jobs[self.jid]["auditor"] = "no-such-audit"
        self.run_for(120)
        self.assertEqual(self.job()["state"], "dead")  # failed, retried by the hub, failed again
        self.assertIn("audit cycle", self.job()["note"])
        self.assertFalse(os.path.exists(self.repo))
        self.assertEqual(self.launcher.launched, [])

    def test_a_lost_lease_drops_the_cycle_and_its_clones(self):
        self.run_for(10)
        self.assertEqual(len(self.launcher.launched), 1)
        self.w.jobs[self.jid]["holder"] = "someone-else"
        self.run_for(120)
        self.assertIsNone(self.L.audit)
        self.assertFalse(os.path.exists(self.repo))
        self.assertEqual(len(self.launcher.launched), 1)

    def test_a_pending_update_stops_the_cycle_at_a_target_boundary(self):
        def first(env):
            self.L._update_pending = lambda now: True
            self.note("nothing")(env)

        self.acts = [first]
        self.run_for(600)
        self.assertEqual(self.targets_run(), [TARGETS[0]])
        self.assertEqual(self.job()["state"], "done")
        self.assertIn("update", self.job()["note"])
        self.assertIn("agents/b.md: not run", self.job()["note"])

    def test_a_refused_admin_read_fails_the_job(self):
        def refused():
            raise HubError("forbidden", status=403)

        self.hub.auditors = refused
        self.run_for(20)  # before the hub's retry claims it again
        self.assertEqual(self.launcher.launched, [])
        self.assertIsNone(self.L.audit)
        self.assertIn("forbidden", self.job()["note"])
        self.assertFalse(os.path.exists(self.repo))

    def test_other_lanes_never_claim_audit_jobs(self):
        self.w.jobs[self.jid]["lane"] = "personal"
        L = listener.Listener(hub=self.w.device("d2", "personal"), launcher=self.launcher, state_dir=self.sd + "2",
                              lane="personal", env={}, prepare=self.prepare, log=lambda m: None,
                              disk_free=lambda: 50.0)
        self.run_for(120, L=L)
        self.assertEqual(self.launcher.launched, [])
        self.assertEqual(self.job()["state"], "approved")


class ImproverCase(Case):
    """An agent-improver audit job instead of agent-audit's."""

    def setUp(self):
        super().setUp()
        self.w.auditors_on["agent-improver"] = True
        self.w.selftests.append(("agent-improver", True, {"files_hash": selftest.files_hash("agent-improver")}))
        self.w.jobs[self.jid].update(title="Audit cycle: agent-improver", auditor="agent-improver",
                                     agent="agent-improver")
        os.makedirs(os.path.join(self.repo, "plugins", "kit-x", "skills", "s"))
        with open(os.path.join(self.repo, "plugins", "kit-x", "skills", "s", "SKILL.md"), "w") as f:
            f.write("a skill\n")


class ImproverCycleTest(ImproverCase):
    def test_one_fresh_agent_improver_session_per_agent_with_its_usage_rows(self):
        self.run_for(600)
        self.assertEqual(self.targets_run(), TARGETS)
        sids = set()
        for cmd, env in self.launcher.launched:
            self.assertEqual(cmd.argv[cmd.argv.index("--agent") + 1], "agent-improver")
            self.assertNotIn("--resume", cmd.argv)
            sids.add(cmd.argv[cmd.argv.index("--session-id") + 1])
        self.assertEqual(len(sids), 3)
        self.assertIn(("admin_usage", "agent", "30d"), self.hub.calls)
        self.assertNotIn(("admin_usage", "repo", "30d"), self.hub.calls)
        self.assertEqual(self.job()["state"], "done")


class ImproverStorageTest(ImproverCase):
    """agent-improver step 5: the run's improvement-record notes become ONE storage job on ops-controller."""

    def record(self, agent):
        text = "improvement-record: %s\n# %s\n## Sources\n- https://code.claude.com/docs/en/sub-agents RECORD-%s" % (
            agent, agent, agent.upper())
        return lambda env: self.cli(env, "target-note", "--outcome", "fixed", "--text", text)

    def others(self):
        return [j for jid, j in self.w.jobs.items() if jid != self.jid]

    def test_two_records_and_a_plain_note_make_one_storage_job(self):
        self.acts = [self.record("a"), self.note("nothing"), self.record("c")]
        self.run_for(600)
        self.assertEqual(self.job()["state"], "done")
        jobs = self.others()
        self.assertEqual(len(jobs), 1, jobs)
        j = jobs[0]
        self.assertEqual((j["repo"], j["state"], j["agent"]), ("me/ops-controller", "approved", "ops-builder"))
        h = j["handoff"]
        for want in ("docs/agent-improvements/a.md", "docs/agent-improvements/c.md", "RECORD-A", "RECORD-C",
                     "docs/agent-improvements/README.md", "<<<data:"):
            self.assertIn(want, h)
        self.assertNotIn("docs/agent-improvements/b.md", h)
        self.assertEqual(len([f for f in self.w.findings if f["fix_job_id"] == j["id"]]), 1)
        self.assertIn("records: storage job started for 2 agents", self.job()["note"])

    def test_no_record_notes_make_no_job(self):
        self.run_for(600)
        self.assertEqual(self.job()["state"], "done")
        self.assertEqual(self.others(), [])

    def test_a_failed_complete_does_not_make_a_second_job(self):
        complete, fails = self.hub.complete, [1]

        def flaky(*a, **kw):
            if fails:
                fails.pop()
                raise HubError("boom", 500, None)
            return complete(*a, **kw)

        self.hub.complete = flaky
        self.acts = [self.record("a")]
        self.run_for(600)
        self.assertEqual(self.job()["state"], "done")
        self.assertEqual(len(self.others()), 1)

    def test_a_stopped_run_makes_no_storage_job(self):
        def first(env):
            self.record("a")(env)
            self.w.kill_switch = True

        self.acts = [first]
        self.run_for(600)
        self.assertEqual(self.job()["state"], "done")
        self.assertEqual(self.others(), [])
        self.assertIn("records: 1 drafted, not stored", self.job()["note"])

    def test_a_refused_storage_job_still_ends_the_run_and_says_so(self):
        def refuse(*a, **kw):
            raise HubError("not_hub_repo", 403, None)

        self.hub.spawn_fix = refuse
        self.acts = [self.record("a")]
        self.run_for(600)
        self.assertEqual(self.job()["state"], "done")
        self.assertIn("records: not stored", self.job()["note"])

    def test_records_are_cut_so_the_handoff_fits_the_hub(self):
        big = "improvement-record: x\n" + "y" * 60_000
        self.acts = [lambda env: self.cli(env, "target-note", "--outcome", "fixed", "--text", big)] * 3
        self.run_for(600)
        self.assertLess(len(self.others()[0]["handoff"]), 100_000)

    def test_an_agent_audit_run_makes_no_storage_job(self):
        self.w.jobs[self.jid].update(title="Audit cycle: agent-audit", auditor="agent-audit", agent="agent-audit")
        self.acts = [self.record("a"), self.record("b"), self.record("c")]
        self.run_for(1200)
        self.assertEqual(self.job()["state"], "done")
        self.assertEqual(self.others(), [])


class ImproverSelftestFirstTest(ImproverCase):
    def test_a_changed_agent_improver_runs_its_selftest_before_the_claim(self):
        self.w.selftests = [x for x in self.w.selftests if x[0] != "agent-improver"]
        self.L.tick(T0)
        argv = self.launcher.launched[0][0].argv
        self.assertEqual(argv[-4:], ["selftest", "--auditor", "agent-improver", "--if-changed"])


class PauseTest(Case):
    def test_usage_hold_before_target_2_then_resume(self):
        def first(env):
            self.w.usage["hub"] = "near_limit"
            self.note("nothing")(env)

        self.acts = [first]
        self.run_for(600)
        self.assertEqual(self.targets_run(), [TARGETS[0]])
        self.assertEqual(self.job()["state"], "building")
        self.assertTrue(self.w.active_flag(self.jid, "usage"))
        self.w.usage["hub"] = "ok"
        self.run_for(600)
        self.assertEqual(self.targets_run(), TARGETS)
        self.assertFalse(self.w.active_flag(self.jid, "usage"))
        self.assertEqual(self.job()["state"], "done")

    def test_a_restarted_listener_resumes_at_the_saved_target(self):
        def first(env):
            self.w.usage["hub"] = "near_limit"
            self.note("nothing")(env)

        self.acts = [first]
        self.run_for(300)
        self.assertEqual(self.targets_run(), [TARGETS[0]])
        self.w.usage["hub"] = "ok"
        L2 = self.make()
        self.run_for(600, L=L2)
        self.assertEqual(self.targets_run(), TARGETS)
        self.assertEqual(self.job()["state"], "done")


class WorkspaceTest(unittest.TestCase):
    def test_auditor_gets_fresh_shallow_clones_in_a_scratch_dir(self):
        tmp = tmpdir()
        self.addCleanup(tmp.cleanup)
        calls = []

        class P:
            returncode, stdout, stderr = 0, "", ""

        def run(argv, **kw):
            calls.append(argv)
            return P()

        sd = os.path.join(tmp.name, "s")
        old = os.path.join(sd, "audit", "j1", "stale")
        os.makedirs(old)
        prep = workspace.Preparer(work_root=os.path.join(tmp.name, "w"), state_dir=sd, env={}, run=run)
        cwd, overlay = prep({"id": "j1", "repo": "me/ops-controller", "related_repos": ["me/ops-hub"],
                             "auditor": "hub-audit"}, "auditor")
        self.assertEqual(cwd, os.path.join(sd, "audit", "j1"))
        self.assertFalse(os.path.exists(old))
        self.assertEqual(json.loads(overlay["OPSCTL_WORKTREES"]),
                         {"me/ops-controller": os.path.join(cwd, "ops-controller"),
                          "me/ops-hub": os.path.join(cwd, "ops-hub")})
        self.assertEqual([c[:5] for c in calls], [["git", "clone", "-q", "--depth", "1"]] * 2)
        self.assertNotIn("OPSCTL_BRANCH", overlay)

class TestRunTest(Case):
    def test_a_test_job_runs_only_its_target_even_when_the_auditor_is_disabled(self):
        self.w.jobs[self.jid]["test_target"] = TARGETS[1]
        self.w.auditors_on["agent-audit"] = False
        self.run_for(600)
        self.assertEqual(self.targets_run(), [TARGETS[1]])
        self.assertEqual(self.job()["state"], "done")
        self.assertIn("%s: nothing" % TARGETS[1], self.job()["note"])

    def test_an_unknown_test_target_fails_the_job_listing_the_valid_targets(self):
        self.w.jobs[self.jid]["test_target"] = "agents/nope.md"
        self.run_for(20)
        self.assertEqual(self.launcher.launched, [])
        self.assertIsNone(self.L.audit)
        self.assertIn("agents/nope.md", self.job()["note"])
        for t in TARGETS:
            self.assertIn(t, self.job()["note"])
        self.assertFalse(os.path.exists(self.repo))

    def test_a_scheduled_job_of_a_disabled_auditor_still_stops(self):
        self.w.auditors_on["agent-audit"] = False
        self.run_for(600)
        self.assertEqual(self.targets_run(), [])
        self.assertIn("agent-audit is disabled", self.job()["note"])


class SelftestFirstTest(Case):
    """auditors-selftest step 7: a changed auditor gets its self-test before the listener claims its next job."""

    def changed(self):
        self.w.selftests.append(("agent-audit", True, {"files_hash": "older"}))

    def selftest_launches(self):
        return [c for c, _ in self.launcher.launched if "selftest" in c.argv]

    def posts_current(self, env):
        self.w.selftests.append(("agent-audit", True, {"files_hash": selftest.files_hash("agent-audit")}))

    def test_a_changed_hash_runs_the_selftest_first_then_claims(self):
        self.changed()
        self.acts = [self.posts_current]
        self.run_for(1)
        self.assertEqual(len(self.selftest_launches()), 1)
        cmd = self.selftest_launches()[0]
        self.assertEqual(cmd.argv[-5:], ["audit", "selftest", "--auditor", "agent-audit", "--if-changed"])
        self.assertEqual(self.job()["state"], "approved")  # not claimed while it runs
        self.assertIsNone(self.L.audit)
        self.run_for(600)
        self.assertEqual(len(self.selftest_launches()), 1)
        self.assertEqual(self.targets_run(), TARGETS)
        self.assertEqual(self.job()["state"], "done")

    def test_equal_hashes_claim_at_once(self):
        self.run_for(1)
        self.assertEqual(self.selftest_launches(), [])
        self.assertIsNotNone(self.L.audit)

    def test_a_failing_hash_is_not_run_again_even_after_a_restart(self):
        self.changed()
        self.acts = [lambda env: self.w.selftests.append(("agent-audit", False, {"files_hash": "older"}))]
        self.run_for(10)
        self.assertEqual(len(self.selftest_launches()), 1)
        L2 = self.make()
        self.run_for(600, L=L2)
        self.assertEqual(len(self.selftest_launches()), 1)


if __name__ == "__main__":
    unittest.main()
