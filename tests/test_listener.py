"""Step 5: the listener. Polls the hub, claims qualifying and approved jobs, launches the stage agent, holds the
lease of every job it claimed, adopts its agents after a restart, keeps to its lane and pauses Builders near the
usage limit."""
import io
import json
import os
import unittest

from opsctl import state, usage
from tests.fakes import FakeHandle, FakeLauncher, agent_of, tmpdir
from tests.memhub3 import World

try:
    from opsctl import listener
except ImportError:  # red: the module does not exist yet
    listener = None

T0 = 1795640000
SIDS = ["11111111-1111-4111-8111-%012d" % i for i in range(1, 50)]


class StubUsage:
    def __init__(self, near=False):
        self.near = near
        self.hits = []

    def record_hit(self, until, now):
        self.hits.append((until, now))

    def scan(self, now):
        pass

    def current(self, now, threshold=90):
        if self.near:
            return {"state": "near_limit", "until": now + 3600, "why": "test"}
        return {"state": "ok"}

    weekly_reading = None

    def weekly(self, now):
        return self.weekly_reading


class Case(unittest.TestCase):
    lane = "personal"

    def setUp(self):
        self.assertIsNotNone(listener, "opsctl.listener is missing")
        self.tmp = tmpdir()
        self.sd = os.path.join(self.tmp.name, "state")
        self.w = World(now=T0)
        self.hub = self.w.device("d1", "personal")
        self.launcher = FakeLauncher()
        self.sids = iter(SIDS)
        self.prepared = []
        self.alive = {}
        self.usage = StubUsage()
        self.L = self.make()

    def make(self, **kw):
        args = dict(hub=self.hub, launcher=self.launcher, state_dir=self.sd, lane=self.lane, env={"PATH": "/bin"},
                    prepare=self.prepare, usage=self.usage, new_sid=lambda: next(self.sids),
                    pid_alive=lambda pid, sid: self.alive.get(pid, False), log=lambda m: None,
                    disk_free=lambda: 50.0, session_exists=lambda cwd, sid: True)
        args.update(kw)
        return listener.Listener(**args)

    def prepare(self, job, role):
        self.prepared.append((job["id"], role))
        return os.path.join(self.tmp.name, "work", job["id"]), {}

    def tearDown(self):
        self.tmp.cleanup()

    def run_for(self, secs, start=None, L=None):
        L = L or self.L
        t0 = self.w.now if start is None else start
        for t in range(int(t0), int(t0) + secs):
            self.w.tick(t)
            L.tick(t)
        self.w.tick(int(t0) + secs)

    def qualifying(self, **kw):
        jid = self.w.create_job("personal", "me/app", "Dark mode", "Add a toggle", **kw)
        self.w.submit(jid)
        return jid

    def approved(self, lane="personal", repo="me/app", **kw):
        kw.setdefault("agent", "ops-builder")  # the Qualifier always sets an agent and a tier
        kw["tier"] = kw.get("tier") or "sonnet"
        jid = self.w.create_job(lane, repo, "Dark mode", "Add a toggle", **kw)
        self.w.jobs[jid].update(state="approved", handoff="# H", tier=kw["tier"])
        return jid

    def argv(self, i=0):
        return self.launcher.launched[i][0].argv

    def flag_of(self, argv, name):
        return argv[argv.index(name) + 1]

    def kinds(self):
        return {c[0] for c in self.hub.calls}


class IdleTest(Case):
    def test_AC_5_1_empty_queue_runs_nothing(self):
        self.run_for(3600)
        self.assertEqual(self.launcher.launched, [])
        self.assertLessEqual(self.kinds(), {"jobs", "claim", "heartbeat", "list_projects"})
        self.assertGreater(len([c for c in self.hub.calls if c[0] == "heartbeat"]), 50)


class LaunchTest(Case):
    def test_AC_5_2_qualifier(self):
        jid = self.qualifying()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=101))
        self.run_for(5)
        self.assertIn(("claim", "qualifying"), self.hub.calls)
        argv = self.argv()
        self.assertEqual(self.flag_of(argv, "--agent"), "qualifier")
        self.assertEqual(self.flag_of(argv, "--session-id"), SIDS[0])
        self.assertEqual(self.w.jobs[jid]["session_ref"], SIDS[0])
        self.assertEqual(self.w.jobs[jid]["holder"], "d1")
        env = self.launcher.launched[0][1]
        self.assertEqual((env["OPSCTL_JOB_ID"], env["OPSCTL_ROLE"]), (jid, "qualifier"))

    def test_AC_5_2_builder(self):
        jid = self.approved(tier="opus")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=102))
        self.run_for(5)
        self.assertIn(("claim", "approved"), self.hub.calls)
        cmd = self.launcher.launched[0][0]
        self.assertEqual((agent_of(cmd), self.flag_of(cmd.argv, "--model")), ("ops-builder", "opus"))
        self.assertEqual(cmd.cwd, os.path.join(self.tmp.name, "work", jid))
        self.assertEqual(self.prepared, [(jid, "builder")])
        self.assertEqual(self.w.jobs[jid]["state"], "building")
        self.assertIn("Add a toggle", cmd.stdin)

    def test_AC_1_5_progress_note_names_the_resolved_repo(self):
        self.approved(repo="app")
        self.prepare = lambda job, role: (os.path.join(self.tmp.name, "work", job["id"]), {"OPSCTL_REPO": "me/app"})
        self.L = self.make(prepare=self.prepare)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=104))
        self.run_for(5)
        texts = [p["text"] for p in self.w.progress]
        self.assertTrue([t for t in texts if "me/app" in t], texts)

    def test_AC_1_5_real_preparer_resolves_a_bare_repo_into_the_progress_note(self):
        from opsctl import workspace

        class Gh:
            default_login = "me"

            def login_for(self, repo):
                return "me"

            def env_for(self, repo, base=None):
                return "me", {}

        prep = workspace.Preparer(work_root=os.path.join(self.tmp.name, "w"), state_dir=self.sd, env={"PATH": "/bin"},
                                  github=Gh())
        jid = self.qualifying()
        self.w.jobs[jid]["repo"] = "app"
        self.L = self.make(prepare=prep)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=105))
        self.run_for(5)
        texts = [p["text"] for p in self.w.progress]
        self.assertTrue([t for t in texts if "repo me/app" in t], texts)

    def test_AC_5_2_one_launch_per_job(self):
        self.approved()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=103))
        self.run_for(300)
        self.assertEqual(len(self.launcher.launched), 1)


class LeaseTest(Case):
    def renews(self, jid):
        return len([c for c in self.hub.calls if c == ("renew", jid)])

    def test_AC_5_3_renews_running_waiting_and_dead(self):
        jid = self.approved()
        h = FakeHandle(ticks=100, pid=104)
        self.launcher.add(h)
        self.run_for(30)
        self.hub.ask(jid, "q?")  # the agent asked, then ends its turn
        self.run_for(300)
        self.assertEqual(self.L.slots[jid]["state"], "waiting")
        self.w.person_answer(self.w.questions[-1]["id"], "x")
        self.L.slots[jid]["state"] = "dead"
        self.L.slots[jid]["dead_at"] = self.w.now
        before = self.renews(jid)
        self.run_for(1200)
        self.assertGreaterEqual(self.renews(jid) - before, 18)
        self.assertEqual(self.w.jobs[jid]["state"], "building")
        self.assertEqual(self.w.jobs[jid]["attempts"], 0)

    def test_AC_5_3_lease_lost_drops_and_kills(self):
        jid = self.approved()
        h = FakeHandle(ticks=10 ** 6, pid=105)
        self.launcher.add(h)
        self.run_for(5)
        self.w.jobs[jid]["holder"] = "someone-else"
        self.run_for(120)
        self.assertNotIn(jid, self.L.slots)
        self.assertTrue(h.killed)

    def test_owner_approve_ends_a_running_qualifier(self):
        jid = self.qualifying(drive="plan")
        self.w.jobs[jid].update(handoff="# H", agent="ops-builder", tier="sonnet", mode="light")
        h = FakeHandle(ticks=10 ** 6, pid=107)
        self.launcher.add(h)
        self.run_for(5)
        self.assertEqual(self.L.slots[jid]["role"], "qualifier")
        self.w.approve(jid)
        self.run_for(120)
        self.assertTrue(h.killed)
        self.assertNotEqual((self.L.slots.get(jid) or {}).get("role"), "qualifier")
        self.assertEqual(self.w.jobs[jid]["handoff"], "# H")

    def test_AC_5_3_wrong_lane_or_gone_drops(self):
        jid = self.approved()
        h = FakeHandle(ticks=10 ** 6, pid=106)
        self.launcher.add(h)
        self.run_for(5)
        del self.w.jobs[jid]
        self.run_for(120)
        self.assertNotIn(jid, self.L.slots)
        self.assertTrue(h.killed)


class WorkRepoTest(Case):
    lane = "work"

    def test_a_repo_found_nowhere_fails_fast_each_attempt_with_no_clone(self):
        from opsctl import workspace
        from opsctl.accounts import GitHub
        from tests.test_workspace import RecordingRun
        self.hub = self.w.device("d1", self.lane)
        run = RecordingRun(exists=())
        prep = workspace.Preparer(work_root=os.path.join(self.tmp.name, "w"), state_dir=self.sd, env={"PATH": "/bin"},
                                  github=GitHub({"default": "workorg"}, env={"PATH": "/bin"}, run=run), run=run,
                                  lane="work", url_for=lambda r: os.path.join(self.tmp.name, "origin", r + ".git"))
        self.L = self.make(prepare=prep)
        jid = self.approved(lane="work", repo="personalowner/tool")
        self.run_for(600)
        j = self.w.jobs[jid]
        self.assertEqual((j["state"], j["attempts"]), ("dead", 3))
        self.assertIn("personalowner/tool is not a work repo here", j["note"])
        self.assertIn("workorg/tool was not found", j["note"])
        self.assertEqual(len([c for c in self.hub.calls if c[:3] == ("complete", jid, "failed")]), 3)
        self.assertEqual(run.clones(), [])
        self.assertEqual(self.launcher.launched, [])


class CloneMismatchTest(Case):
    def test_a_clone_mismatch_flags_devops_once_and_does_not_fail_the_job(self):
        from opsctl import workspace

        def prepare(job, role):
            raise workspace.CloneMismatch("clone of x, not y")
        self.L = self.make(prepare=prepare)
        jid = self.approved()
        self.run_for(60)
        self.assertEqual([c for c in self.hub.calls if c[:3] == ("complete", jid, "failed")], [])
        flags = [f for f in self.w.flags if f["job_id"] == jid and f["kind"] == "devops"]
        self.assertEqual(len(flags), 1)
        self.assertIn("clone of x, not y", flags[0]["reason"])

    def test_a_plain_workspace_error_still_fails_the_job(self):
        from opsctl import workspace

        def prepare(job, role):
            raise workspace.WorkspaceError("boom")
        self.L = self.make(prepare=prepare)
        jid = self.approved()
        self.run_for(60)
        self.assertTrue([c for c in self.hub.calls if c[:3] == ("complete", jid, "failed")])


class ProjectCapTest(Case):
    """Projects phase 3 step 7: a lane over its project usage cap claims with exclude_projects until the reset."""
    lane = "work"
    RESET = T0 + 3 * 86400

    def setUp(self):
        super().setUp()
        self.logs = []
        self.hub = self.w.device("d1", self.lane)
        self.w.settings = {"project_usage_cap_pct": 90, "project_usage_cap_pct_work": 50}
        self.w.summary = {"totals": {"cost_usd": 4}, "projects": {"cost_usd": 3}}
        self.usage.weekly_reading = {"pct": 80, "resets_at": self.RESET}
        self.L = self.make(log=self.logs.append)

    def jobs(self):
        section = self.approved(lane=self.lane, repo="o/a", project_id="p1", project_role="section")
        change = self.approved(lane=self.lane, repo="o/b", project_id="p1", project_role="change")
        plan = self.w.create_job(self.lane, "o/c", "Plan", "p", project_id="p1", project_role="plan")
        self.w.submit(plan)
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, pid=200 + i) for i in range(5)])
        return section, change, plan

    def claims(self):
        return [c for c in self.hub.calls if c[0] == "claim"]

    def cap_lines(self):
        return [m for m in self.logs if m.startswith("project cap")]

    def test_P3_7_work_lane_over_its_cap_excludes_projects_and_logs_once(self):
        section, change, plan = self.jobs()
        self.run_for(120)
        self.assertIn(("claim", "approved", "exclude_projects"), self.claims())
        self.assertIn(("claim", "qualifying", "exclude_projects"), self.claims())
        self.assertNotIn(("claim", "approved"), self.claims())
        self.assertEqual((self.w.jobs[section]["state"], self.w.jobs[change]["state"]), ("approved", "building"))
        self.assertIsNone(self.w.jobs[plan]["holder"])
        self.assertEqual(self.cap_lines(), ["project cap 60%% >= 50%% (work lane) until %s" % usage.utc(self.RESET)])
        self.assertEqual(self.w.summary_since[0], usage.utc(self.RESET - 7 * 86400))

    def test_P3_7_personal_lane_reads_its_own_cap(self):
        self.lane = "personal"
        self.hub = self.w.device("d2", "personal")
        self.w.settings = {"project_usage_cap_pct": 50, "project_usage_cap_pct_work": 90}
        self.L = self.make(log=self.logs.append)
        self.jobs()
        self.run_for(60)
        self.assertIn(("claim", "approved", "exclude_projects"), self.claims())
        self.assertEqual(len(self.cap_lines()), 1)
        self.assertIn("(personal lane)", self.cap_lines()[0])

    def test_hub_lane_reads_the_hub_cap_not_the_work_cap(self):
        self.lane = "hub"
        self.hub = self.w.device("d3", "hub")
        self.w.settings = {"project_usage_cap_pct_hub": 10, "project_usage_cap_pct_work": 90}
        self.w.summary = {"totals": {"cost_usd": 5}, "projects": {"cost_usd": 1}}
        self.L = self.make(log=self.logs.append)
        self.assertTrue(self.L._projects_capped(T0))
        self.jobs()
        self.run_for(60)
        self.assertIn(("claim", "approved", "exclude_projects"), self.claims())
        self.assertIn("(hub lane)", self.cap_lines()[0])

    def test_P3_7_under_the_cap_claims_without_the_flag(self):
        self.w.settings["project_usage_cap_pct_work"] = 70
        section, _, _ = self.jobs()
        self.run_for(60)
        self.assertNotIn(("claim", "approved", "exclude_projects"), self.claims())
        self.assertEqual(self.w.jobs[section]["state"], "building")
        self.assertEqual(self.cap_lines(), [])

    def test_P3_7_cap_lifts_after_the_reset(self):
        self.usage.weekly_reading = {"pct": 80, "resets_at": T0 + 100}
        section, _, _ = self.jobs()
        self.run_for(60)
        self.assertEqual(self.w.jobs[section]["state"], "approved")
        self.usage.weekly_reading = {"pct": 4, "resets_at": T0 + 7 * 86400}
        self.run_for(300, start=T0 + 60)
        self.assertEqual(self.w.jobs[section]["state"], "building")
        self.assertEqual(self.cap_lines()[1:], ["project cap lifted (work lane)"])
        self.assertEqual(self.claims()[-1], ("claim", "approved"))

    def test_P3_7_cap_is_read_at_most_every_5_minutes(self):
        self.jobs()
        self.run_for(1200)
        self.assertLessEqual(len(self.w.summary_since), 5)
        self.assertGreaterEqual(len(self.w.summary_since), 2)
        self.assertEqual(len(self.cap_lines()), 1)

    def test_P3_7_a_hub_error_keeps_the_last_state(self):
        self.jobs()
        self.run_for(60)
        self.w.hub_errors = {"get_settings", "runs_summary"}
        self.run_for(700, start=T0 + 60)
        self.assertEqual(self.claims()[-1][2:], ("exclude_projects",))
        self.assertEqual(len(self.cap_lines()), 1)

    def test_P3_7_no_state_yet_and_a_hub_error_does_not_block(self):
        self.w.hub_errors = {"get_settings", "runs_summary"}
        section, _, _ = self.jobs()
        self.run_for(60)
        self.assertEqual(self.w.jobs[section]["state"], "building")


def limit_log(path, reset):
    """A claude stream-json log whose run stopped on the usage limit: a rejected rate_limit_event and the message."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        for o in ({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": reset,
                                                                   "rateLimitType": "five_hour"}},
                  {"type": "result", "is_error": True, "result": "You've hit your limit · resets 3pm"}):
            f.write(json.dumps(o) + "\n")
    return path


class UsagePauseCase(Case):
    """Job 202e8ebc: a run that stops on the Claude usage limit pauses its slot instead of going dead."""

    def hit_handle(self, pid, reset, ticks=30, name=None):
        h = FakeHandle(ticks=ticks, rc=1, pid=pid)
        h.out_path = limit_log(os.path.join(self.tmp.name, "logs", name or "%d.json" % pid), reset)
        return h

    def active(self, jid, kind):
        return [f for f in self.w.flags if f["job_id"] == jid and f["kind"] == kind and f["cleared_at"] is None]


class UsagePauseTest(UsagePauseCase):
    def test_S4_builder_on_the_limit_is_paused_not_dead(self):
        jid = self.approved()
        reset = T0 + 6 * 3600
        L = self.make(hold_dead=1800)
        self.launcher.add(self.hit_handle(201, reset))
        self.run_for(10, L=L)
        attempts = self.w.jobs[jid]["attempts"]
        self.run_for(110, L=L)
        s = L.slots[jid]
        self.assertEqual((s["state"], s["resume_at"]), ("usage", reset + 120))
        about = listener.utc(reset + 120)
        self.assertEqual([f["reason"] for f in self.active(jid, "usage")], ["Claude usage limit; resumes about %s" % about])
        self.assertIn("builder paused for the Claude usage limit; continues about %s" % about,
                      [p["text"] for p in self.w.progress])
        self.assertIn(("set_usage", "near_limit", "hit"), self.hub.calls)
        self.assertEqual(self.usage.hits[0][0], reset)
        self.run_for(1800 + 3600, L=L)
        self.assertEqual(L.slots[jid]["state"], "usage")
        self.assertNotIn(("complete", jid, "failed"), self.hub.calls)
        self.assertEqual((self.w.jobs[jid]["state"], self.w.jobs[jid]["attempts"]), ("building", attempts))
        self.assertEqual(self.active(jid, "stalled") + self.active(jid, "devops"), [])
        self.assertEqual(len(self.launcher.launched), 1)

    def test_S4_a_usage_slot_holds_its_branch_but_no_build_room(self):
        jid = self.approved()
        self.launcher.add(self.hit_handle(202, T0 + 6 * 3600))
        self.run_for(120)
        self.assertEqual(self.L.slots[jid]["state"], "usage")
        self.assertTrue(self.L._build_room())
        self.assertFalse(self.L._repo_room("other", ["me/app"], self.L._slot_branch(jid, self.L.slots[jid])))

    def test_S4_an_ordinary_failure_still_goes_dead(self):
        jid = self.approved()
        h = FakeHandle(ticks=30, rc=1, pid=203)
        h.out_path = os.path.join(self.tmp.name, "logs", "203.json")
        os.makedirs(os.path.dirname(h.out_path), exist_ok=True)
        with open(h.out_path, "w") as f:
            f.write(json.dumps({"type": "result", "is_error": True, "result": "API Error: 500"}) + "\n")
        self.launcher.add(h)
        self.run_for(120)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertEqual(self.active(jid, "usage"), [])


class UsageResumeTest(UsagePauseCase):
    def pause(self, L, reset):
        jid = self.approved()
        self.launcher.add(self.hit_handle(301, reset, name="first.json"))
        self.run_for(600, L=L)
        self.assertEqual(L.slots[jid]["state"], "usage")
        return jid

    def test_S5_paused_builder_resumes_its_session_before_new_work_and_pauses_again_on_a_new_hit(self):
        L = self.make(max_builds=1)
        jid = self.pause(L, T0 + 600)
        waiting = self.approved()
        self.launcher.add(self.hit_handle(302, T0 + 7200, ticks=60, name="second.json"))
        self.run_for(119, L=L)  # up to T0 + 719: still before resume_at
        self.assertEqual(len(self.launcher.launched), 1)
        self.run_for(2, L=L)  # the poll at T0 + 720
        self.assertEqual(len(self.launcher.launched), 2)
        cmd = self.launcher.launched[1][0]
        self.assertEqual(self.flag_of(cmd.argv, "--resume"), SIDS[0])
        self.assertIn("The Claude usage limit reset; continue exactly where you stopped.", cmd.stdin)
        self.assertEqual(L.slots[jid]["state"], "running")
        self.assertEqual(self.active(jid, "usage"), [])
        self.assertIn("builder resumed after the usage limit", [p["text"] for p in self.w.progress])
        self.assertEqual(self.w.jobs[waiting]["state"], "approved")  # the resumed Builder took the only build slot
        self.run_for(120, L=L)
        self.assertEqual((L.slots[jid]["state"], L.slots[jid]["resume_at"]), ("usage", T0 + 7200 + 120))
        self.assertEqual(len(self.active(jid, "usage")), 1)

    def test_S5_a_paused_builder_waits_for_build_room(self):
        L = self.make()
        other = self.approved(repo="me/other")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=304))
        self.run_for(5, L=L)
        self.assertEqual(L.slots[other]["state"], "running")
        jid = self.pause(L, T0 + 600)
        L.max_builds = 1  # the other job's running Builder fills the only build slot
        self.run_for(600, L=L)
        self.assertEqual(L.slots[jid]["state"], "usage")
        self.assertEqual(len(self.launcher.launched), 2)

    def test_S5_resumes_even_while_usage_is_near_the_threshold(self):
        L = self.make()
        jid = self.pause(L, T0 + 600)
        self.usage.near = True
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=303))
        self.run_for(150, L=L)
        self.assertEqual(self.flag_of(self.launcher.launched[1][0].argv, "--resume"), SIDS[0])
        self.assertEqual(L.slots[jid]["state"], "running")


class UsageAuxTest(UsagePauseCase):
    def test_S7_steven_on_the_limit_keeps_his_try_raises_no_helpmee_and_runs_again_after_the_reset(self):
        from opsctl import watchdog
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=20, rc=0, pid=401))
        self.run_for(10)
        self.hub.ask(jid, "stdlib json or a new dep?")
        q = self.w.open_questions(jid)[0]
        reset = self.w.now + 3600
        self.launcher.add(self.hit_handle(402, reset, ticks=20))
        self.run_for(120)
        roles = [env["OPSCTL_ROLE"] for _, env in self.launcher.launched]
        self.assertEqual(roles, ["builder", "steven"])
        self.assertEqual(self.L.tries.get("steven:%s" % q["id"], 0), 0)
        self.assertEqual(self.L.usage_until, reset + 120)
        self.assertIn(("set_usage", "near_limit", "hit"), self.hub.calls)
        self.run_for(reset + 119 - self.w.now)
        self.assertEqual(len(self.launcher.launched), 2)
        self.assertEqual(self.active(jid, "helpmee"), [])
        self.assertNotIn(("ask", jid, "owner"), self.hub.calls)
        self.assertEqual(watchdog.run(self.hub, self.sd, self.w.now, out=io.StringIO(), mtime=lambda p: self.w.now,
                                      pid_alive=lambda pid, sid: True), 0)
        self.assertEqual(self.active(jid, "stalled"), [])
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=403))
        self.run_for(60)
        self.assertEqual([env["OPSCTL_ROLE"] for _, env in self.launcher.launched], ["builder", "steven", "steven"])
        self.assertEqual(self.L.tries.get("steven:%s" % q["id"]), 1)


class UsageGateFixTest(UsagePauseCase):
    """Job 202e8ebc verifier findings: a failed resume, Devops on the limit, a restart while paused."""

    def test_S5_a_failed_resume_keeps_the_job_paused_and_tries_again(self):
        jid = self.approved()
        self.launcher.add(self.hit_handle(601, T0 + 600))
        self.run_for(600)
        self.assertEqual(self.L.slots[jid]["state"], "usage")
        self.run_for(200)  # the resume at T0 + 720 finds no claude (the launcher has no handle): launch fails
        self.assertEqual(len(self.launcher.launched), 2)
        self.assertNotIn(("complete", jid, "failed"), self.hub.calls)
        self.assertEqual((self.L.slots[jid]["state"], self.w.jobs[jid]["state"]), ("usage", "building"))
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=602))
        self.run_for(400)
        self.assertEqual(self.L.slots[jid]["state"], "running")
        self.assertEqual(self.flag_of(self.argv(-1), "--resume"), SIDS[0])

    def test_S7_devops_on_the_limit_keeps_its_try_and_runs_again_after_the_reset(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=611))
        self.run_for(10)
        self.hub.set_flag(jid, "devops", "auth broken")
        reset = self.w.now + 3600
        self.launcher.add(self.hit_handle(612, reset, ticks=20))
        self.run_for(120)
        keys = [k for k in self.L.tries if k.startswith("devops:")]
        self.assertEqual([self.L.tries[k] for k in keys], [0])
        self.run_for(reset + 119 - self.w.now)
        self.assertEqual(len(self.launcher.launched), 2)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=613))
        self.run_for(60)
        self.assertEqual([env["OPSCTL_ROLE"] for _, env in self.launcher.launched], ["builder", "devops", "devops"])
        self.assertEqual(self.active(jid, "helpmee"), [])

    def test_S4_a_paused_slot_survives_a_listener_restart(self):
        jid = self.approved()
        self.launcher.add(self.hit_handle(621, T0 + 3600))
        self.run_for(120)
        L2 = self.make()
        self.run_for(60, L=L2)
        self.assertEqual((L2.slots[jid]["state"], L2.slots[jid]["resume_at"]), ("usage", T0 + 3720))
        self.assertEqual(L2.usage_until, T0 + 3720)


class DeadTest(Case):
    def test_AC_5_4_exit_without_finishing_is_dead_and_not_relaunched(self):
        jid = self.approved()  # past the auto-resume cap: 1 start + 2 resumes, then dead
        self.launcher.add(*[FakeHandle(ticks=30, rc=0, pid=107 + 1000 * i) for i in range(3)])
        self.run_for(600)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertEqual([agent_of(c) for c, _ in self.launcher.launched].count("ops-builder"), 3)
        self.assertEqual(self.w.jobs[jid]["state"], "building")

    def test_AC_5_4_killed_is_dead(self):
        jid = self.approved()
        h = FakeHandle(ticks=10 ** 6, pid=108)
        self.launcher.add(h)
        self.run_for(10)
        h.killed = True
        self.run_for(10)
        self.assertEqual(self.L.slots[jid]["state"], "dead")

    def test_AC_5_4_finished_job_drops_slot(self):
        jid = self.approved()
        h = FakeHandle(ticks=20, rc=0, pid=109)
        self.launcher.add(h)
        self.run_for(10)
        self.hub.report(jid, "PR", state="review", pr_url="https://github.com/me/app/pull/1")
        self.hub.complete(jid, "done", pr_url="https://github.com/me/app/pull/1")
        self.run_for(60)
        self.assertNotIn(jid, self.L.slots)

    def test_AC_5_4_dead_too_long_is_completed_failed(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=110), FakeHandle(ticks=10 ** 6, pid=111))
        L = self.make(hold_dead=1800)
        self.run_for(3, L=L)
        self.w._set_flag(jid, "helpmee", "stuck", "owner")  # a flagged Builder is not auto-resumed
        self.run_for(1800 + 200, L=L)
        self.assertEqual(self.w.jobs[jid]["attempts"], 1)
        self.assertIn(("complete", jid, "failed"), self.hub.calls)


    def test_AC_5_4_exit_in_review_is_dead_not_dropped(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=40, rc=1, pid=115))  # rc 0 would auto-resume it (AutoResumeTest)
        self.run_for(10)
        self.hub.report(jid, "PR open", state="review", pr_url="https://github.com/me/app/pull/2")
        self.run_for(300)
        self.assertIn(jid, self.L.slots)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertEqual(len(self.launcher.launched), 1)

    def test_AC_5_3_reclaimed_job_kills_the_old_agent(self):
        jid = self.approved()
        old, new = FakeHandle(ticks=10 ** 6, pid=116), FakeHandle(ticks=10 ** 6, pid=117)
        self.launcher.add(old, new)
        self.run_for(5)
        self.w.jobs[jid].update(state="approved", holder=None, lease_expires_at=None)  # lease lapsed, back in the queue
        self.L._poll(self.w.now)
        self.assertTrue(old.killed)
        self.assertIs(self.L.handles.get(jid), new)


class AutoResumeTest(Case):
    """Jobs b54bbc28, 10bdbd58: a Builder ended its turn with background work pending and headless -p exited rc 0."""

    def progress_texts(self, jid):
        return [p["text"] for p in self.w.progress if p["job_id"] == jid]

    def test_exit_rc0_building_resumes_the_same_session(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=30, rc=0, pid=130), FakeHandle(ticks=10 ** 6, pid=131))
        self.run_for(100)
        self.assertEqual(len(self.launcher.launched), 2)
        self.assertEqual(self.flag_of(self.argv(1), "--resume"), self.flag_of(self.argv(0), "--session-id"))
        self.assertTrue(any("auto-resumed" in t for t in self.progress_texts(jid)), self.progress_texts(jid))
        self.assertEqual(self.L.slots[jid]["state"], "running")

    def test_exit_rc0_with_a_devops_flag_is_dead(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=30, rc=0, pid=132))
        self.run_for(10)
        self.hub.set_flag(jid, "devops", "gh auth fails")
        self.run_for(100)
        self.assertEqual([agent_of(c) for c, _ in self.launcher.launched].count("ops-builder"), 1)
        self.assertEqual(self.L.slots[jid]["state"], "dead")


class AutoResumeCapTest(Case):
    def builders(self):
        return [agent_of(c) for c, _ in self.launcher.launched].count("ops-builder")

    def stalled(self, jid):
        return [f["reason"] for f in self.w.flags if f["job_id"] == jid and f["kind"] == "stalled"]

    def test_three_exits_building_set_stalled(self):
        jid = self.approved()
        self.launcher.add(*[FakeHandle(ticks=30, rc=0, pid=140 + i) for i in range(3)])
        self.run_for(600)
        self.assertEqual(self.builders(), 3)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertIn(("set_flag", jid, "stalled"), self.hub.calls)
        self.assertEqual(len(self.stalled(jid)), 1)
        self.assertIn("cap", self.stalled(jid)[0])
        self.assertIn("building", self.stalled(jid)[0])


class UsageTest(Case):
    def test_AC_5_5_failed_usage_put_is_retried(self):
        sent = []
        self.hub.set_usage = lambda st, ttl=None: sent.append(st) or False
        self.usage.near = True
        self.run_for(120)
        self.assertGreaterEqual(len(sent), 2)

    def test_AC_5_5_near_limit_stops_builders(self):
        self.usage.near = True
        self.approved()
        self.run_for(300)
        self.assertNotIn(("claim", "approved"), self.hub.calls)
        self.assertEqual(self.launcher.launched, [])
        self.assertEqual(len([c for c in self.hub.calls if c == ("set_usage", "near_limit")]), 1)

    def test_AC_5_5_hub_flag_near(self):
        self.w.usage["personal"] = "near_limit"
        self.approved()
        self.run_for(120)
        self.assertNotIn(("claim", "approved"), self.hub.calls)
        self.assertEqual(self.launcher.launched, [])

    def test_AC_5_5_back_to_ok(self):
        self.usage.near = True
        self.approved()
        self.run_for(60)
        self.usage.near = False
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=113))
        self.run_for(120)
        self.assertIn(("set_usage", "ok"), self.hub.calls)
        self.assertIn(("claim", "approved"), self.hub.calls)


class LaneTest(Case):
    def test_AC_5_6_listener_needs_a_lane(self):
        with self.assertRaises(ValueError):
            self.make(lane=None)

    def test_AC_5_6_misregistered_device_launches_nothing(self):
        L = self.make(lane="work")  # the hub thinks d1 is personal
        self.approved("personal")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=114))
        self.run_for(120, L=L)
        self.assertEqual(self.launcher.launched, [])

    def test_AC_5_6_two_devices_two_lanes(self):
        pj = self.approved("personal")
        wj = self.approved("work", repo="corp/tool")
        work_hub = self.w.device("w1", "work")
        work_launcher = FakeLauncher(FakeHandle(ticks=10 ** 6, pid=201))
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=202))
        LW = self.make(hub=work_hub, launcher=work_launcher, lane="work", state_dir=self.sd + "-work")
        for t in range(T0, T0 + 120):
            self.w.tick(t)
            self.L.tick(t)
            LW.tick(t)
        self.assertEqual((self.w.jobs[pj]["holder"], self.w.jobs[wj]["holder"]), ("d1", "w1"))
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertEqual(len(work_launcher.launched), 1)
        self.assertEqual(work_launcher.launched[0][1]["OPSCTL_JOB_ID"], wj)


class AdoptTest(Case):
    def test_AC_5_7_restart_adopts_live_agent(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=301))
        self.run_for(10)
        self.alive[301] = True
        L2 = self.make()  # a new listener process: same state dir
        self.run_for(120, L=L2)
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertEqual(L2.slots[jid]["state"], "running")
        self.assertEqual(self.w.jobs[jid]["attempts"], 0)
        self.assertIn(("renew", jid), self.hub.calls)

    def test_AC_5_7_restart_with_gone_pid_marks_dead(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=302))
        self.run_for(10)
        L2 = self.make()
        self.run_for(120, L=L2)
        self.assertEqual(L2.slots[jid]["state"], "dead")
        self.assertEqual(self.w.jobs[jid]["state"], "building")
        self.assertEqual(len(self.launcher.launched), 1)

    def test_AC_5_7_state_file_has_slots(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=303))
        self.run_for(10)
        s = state.load(self.sd)["listener"]["slots"][jid]
        self.assertEqual((s["role"], s["pid"], s["session_id"], s["state"]), ("builder", 303, SIDS[0], "running"))


class DryRunTest(Case):
    def test_AC_5_8_dry_run_prints_and_launches_nothing(self):
        q = self.qualifying()
        a = self.approved()
        out = io.StringIO()
        listener.dry_run(self.hub, "personal", out)
        text = out.getvalue()
        self.assertIn("%s: would start qualifier" % q, text)
        self.assertIn("%s: would start builder" % a, text)
        self.assertEqual(self.launcher.launched, [])
        self.assertLessEqual(self.kinds(), {"jobs"})



class FakeSystemctl:
    """systemctl --user for opsctl-update.service: records argv; `active` says whether the unit runs."""

    def __init__(self):
        self.calls, self.active = [], False

    def __call__(self, argv):
        self.calls.append(list(argv))
        if "is-active" in argv:
            return (3, "activating") if self.active else (3, "inactive")  # a running oneshot is "activating"
        if "start" in argv:
            self.active = True  # until the test says the pass ended
        return 0, ""

    def starts(self):
        return [c for c in self.calls if "start" in c]


class FakeGit:
    """The main poll's git: path -> (slug, HEAD, remote sha); records (path, args, slug)."""

    def __init__(self, repos):
        self.repos, self.calls, self.branch = repos, [], {}  # branch: path -> the checked-out branch (default main)
        self.ahead = set()  # paths whose HEAD has the remote sha (unpushed local commits)

    def __call__(self, path, args, slug=None):
        self.calls.append((path, list(args), slug))
        name, head, remote = self.repos[path]
        if args[:2] == ["config", "--get"]:
            return 0, "https://github.com/%s.git" % name
        if args[0] == "symbolic-ref":
            return 0, "origin/main"
        if args[:2] == ["rev-parse", "HEAD"]:
            return 0, head
        if args == ["rev-parse", "--abbrev-ref", "HEAD"]:
            return 0, self.branch.get(path, "main")
        if args[:2] == ["merge-base", "--is-ancestor"]:
            return (0 if path in self.ahead else 1), ""
        if args[0] == "ls-remote":
            return (0, "%s\trefs/heads/main" % remote) if remote else (2, "")
        raise AssertionError("unexpected git %s" % args)

    def ls_remotes(self):
        return [c for c in self.calls if c[1][0] == "ls-remote"]


class MainPollTest(Case):
    """Every UPDATE_POLL the default instance queues a merge pass (main:<repo>@<sha7>) for each hub-repo checkout whose
    remote default branch moved: merges no job here held. Only ls-remote; nothing fetched."""

    def setUp(self):
        super().setUp()
        from unittest import mock
        from opsctl import config
        home = os.path.join(self.tmp.name, "home")
        self.ctl = os.path.join(self.tmp.name, "live", "ops-controller")
        paths = [self.ctl] + [os.path.join(home, "code", n) for n in ("ops-qol-agents", "personal-planner", "ops-hub")]
        for p in paths:
            os.makedirs(os.path.join(p, ".git"))
        self.paths = dict(zip(("ops-controller", "ops-qol-agents", "personal-planner", "ops-hub"), paths))
        self.git = FakeGit({p: ("me/" + n, "a" * 40, "a" * 40) for n, p in self.paths.items()})
        patcher = mock.patch.object(config, "HERE", self.ctl)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sc, self.logs = FakeSystemctl(), []
        self.L = self.make(systemctl=self.sc, poll_git=self.git, log=self.logs.append,
                           env={"PATH": "/bin", "HOME": home})

    def moved(self, name, sha="b" * 40):
        p = self.paths[name]
        self.git.repos[p] = self.git.repos[p][:2] + (sha,)

    def queue(self):
        from opsctl import updater
        return updater.merge_queue(self.sd)

    def test_a_remote_move_queues_one_main_entry_and_fetches_nothing(self):
        self.moved("ops-hub")
        self.L._main_poll(T0)
        q = self.queue()
        self.assertEqual([(e["job_id"], e["repos"], e["queued_at"]) for e in q],
                         [("main:me/ops-hub@bbbbbbb", ["me/ops-hub"], T0)])
        self.assertEqual(len(self.git.ls_remotes()), 4)
        self.assertEqual({c[2] for c in self.git.ls_remotes()}, {"me/" + n for n in self.paths})
        for _, args, _ in self.git.calls:
            self.assertNotIn(args[0], ("fetch", "pull", "merge", "reset", "checkout", "switch", "stash"))
        self.assertEqual(self.sc.starts(), [])

    def test_the_same_sha_twice_queues_one_entry_and_is_retried_at_most_hourly(self):
        from opsctl import listener as lst, updater
        self.moved("ops-qol-agents")
        self.L._main_poll(T0)
        self.L._main_poll(T0 + lst.UPDATE_POLL)
        self.assertEqual(len(self.queue()), 1)
        updater.merge_queue(self.sd, remove=[self.queue()[0]["job_id"]])  # the pass ran; the pull failed
        self.L._main_poll(T0 + 2 * lst.UPDATE_POLL)
        self.assertEqual(self.queue(), [])
        self.L._main_poll(T0 + 3600 + lst.UPDATE_POLL)
        self.assertEqual(len(self.queue()), 1)

    def test_a_restarted_listener_still_retries_the_same_sha_at_most_hourly(self):
        from opsctl import listener as lst, updater
        self.moved("ops-controller")
        self.L._main_poll(T0)
        updater.merge_queue(self.sd, remove=[self.queue()[0]["job_id"]])  # rolled back: setup restarts the listener
        restarted = self.make(systemctl=self.sc, poll_git=self.git, log=self.logs.append, env=self.L.env)
        restarted._main_poll(T0 + lst.UPDATE_POLL)
        self.assertEqual(self.queue(), [])
        restarted._main_poll(T0 + 3600 + lst.UPDATE_POLL)
        self.assertEqual(len(self.queue()), 1)

    def test_a_new_sha_queues_a_new_entry(self):
        from opsctl import listener as lst
        self.moved("ops-hub")
        self.L._main_poll(T0)
        self.moved("ops-hub", "c" * 40)
        self.L._main_poll(T0 + lst.UPDATE_POLL)
        self.assertEqual([e["job_id"] for e in self.queue()], ["main:me/ops-hub@bbbbbbb", "main:me/ops-hub@ccccccc"])

    def test_polls_only_every_update_poll(self):
        from opsctl import listener as lst
        self.L._main_poll(T0)
        self.L._main_poll(T0 + lst.UPDATE_POLL - 1)
        self.assertEqual(len(self.git.ls_remotes()), 4)
        self.assertEqual(lst.UPDATE_POLL, 300)

    def test_a_running_pass_means_no_entry_and_no_ls_remote(self):
        self.moved("ops-hub")
        self.sc.active = True
        self.L._main_poll(T0)
        self.assertEqual(self.queue(), [])
        self.assertEqual(self.git.calls, [])

    def test_without_systemctl_or_in_a_named_instance_nothing_polls(self):
        self.moved("ops-hub")
        for L in (self.make(systemctl=None, poll_git=self.git),
                  self.make(systemctl=self.sc, poll_git=self.git, env={"PATH": "/bin", "OPSCTL_INSTANCE": "hub"})):
            L._main_poll(T0)
        self.assertEqual(self.git.calls, [])
        self.assertEqual(self.queue(), [])

    def test_a_remote_equal_to_the_installed_stamp_queues_nothing(self):
        from opsctl import updater
        self.moved("ops-qol-agents")
        os.makedirs(updater.update_dir(self.sd), exist_ok=True)
        with open(updater.installed_file(self.sd), "w") as f:
            json.dump({updater.AGENTS: "b" * 40}, f)
        self.L._main_poll(T0)
        self.assertEqual(self.queue(), [])

    def test_an_off_branch_checkout_is_not_read_and_queues_nothing(self):
        self.moved("ops-hub")
        self.git.branch[self.paths["ops-hub"]] = "feature"
        self.L._main_poll(T0)
        self.assertEqual(self.queue(), [])
        self.assertNotIn(self.paths["ops-hub"], [c[0] for c in self.git.ls_remotes()])
        self.assertEqual(self.logs, [])

    def test_a_devops_branch_checkout_is_polled_as_the_pass_recovers_it(self):
        self.moved("ops-hub")
        self.git.branch[self.paths["ops-hub"]] = "devops/fix"
        self.L._main_poll(T0)
        self.assertEqual([e["repos"] for e in self.queue()], [["me/ops-hub"]])

    def test_a_checkout_ahead_of_its_remote_queues_nothing(self):
        self.moved("ops-hub")
        self.git.ahead.add(self.paths["ops-hub"])
        self.L._main_poll(T0)
        self.assertEqual(self.queue(), [])

    def test_a_missing_checkout_is_not_polled(self):
        import shutil
        shutil.rmtree(self.paths["ops-hub"])
        self.L._main_poll(T0)
        self.assertEqual(len(self.git.ls_remotes()), 3)

    def test_an_ls_remote_failure_is_logged_once_and_queues_nothing(self):
        from opsctl import listener as lst
        self.moved("ops-hub", "")
        self.L._main_poll(T0)
        self.L._main_poll(T0 + lst.UPDATE_POLL)
        self.assertEqual(self.queue(), [])
        self.assertEqual(len([m for m in self.logs if self.paths["ops-hub"] in m]), 1, self.logs)

    def test_the_listener_poll_runs_it(self):
        self.moved("ops-hub")
        self.L._poll(T0)
        self.assertEqual([e["job_id"] for e in self.queue()], ["main:me/ops-hub@bbbbbbb"])


class SweepCommandTest(Case):
    def claim(self, env=None):
        self.sc = FakeSystemctl()
        self.L = self.make(systemctl=self.sc, device="me@pc", **({"env": env} if env else {}))
        c = self.w.create_commands(["d1"], kind="sweep")[0]
        self.run_for(120)
        return c

    def test_a_sweep_command_starts_the_sweep_unit(self):
        c = self.claim()
        self.assertEqual(self.sc.starts(), [["systemctl", "--user", "start", "--no-block", "opsctl-sweep.service"]])
        with open(os.path.join(self.sd, "sweep", "pending.json")) as f:
            self.assertEqual(json.load(f)["command_id"], c["id"])
        self.assertFalse(os.path.exists(os.path.join(self.sd, "update", "pending.json")))
        self.assertEqual(self.w.commands[0]["state"], "running")

    def test_the_hub_instance_starts_its_own_sweep_unit(self):
        self.claim(env={"PATH": "/bin", "OPSCTL_INSTANCE": "hub"})
        self.assertEqual(self.sc.starts(), [["systemctl", "--user", "start", "--no-block", "opsctl-sweep@hub.service"]])


class UpdateCommandTest(Case):
    def setUp(self):
        super().setUp()
        self.sc = FakeSystemctl()
        self.L = self.make(systemctl=self.sc, device="me@pc")
        self.pending = os.path.join(self.sd, "update", "pending.json")

    def test_pending_command_starts_the_unit_once(self):
        c = self.w.create_commands(["d1"])[0]
        self.run_for(120)
        self.assertEqual(self.sc.starts(), [["systemctl", "--user", "start", "--no-block", "opsctl-update.service"]])
        with open(self.pending) as f:
            self.assertEqual(json.load(f)["command_id"], c["id"])
        self.assertEqual(self.w.commands[0]["state"], "running")

    def test_no_second_start_while_the_unit_runs(self):
        self.w.create_commands(["d1"])
        self.run_for(40)
        self.w.commands[0]["state"] = "done"
        os.remove(self.pending)  # the pass reported
        self.w.create_commands(["d1"])
        n = len([c for c in self.hub.calls if c[0] == "claim_command"])
        self.run_for(300)  # the unit is still active: no claim, no start
        self.assertEqual(len(self.sc.starts()), 1)
        self.assertEqual(len([c for c in self.hub.calls if c[0] == "claim_command"]), n)
        self.sc.active = False
        self.run_for(40)
        self.assertEqual(len(self.sc.starts()), 2)

    def last(self, next_at):
        os.makedirs(os.path.join(self.sd, "update"), exist_ok=True)
        with open(os.path.join(self.sd, "update", "last.json"), "w") as f:
            json.dump({"status": "failed", "retry": {"attempt": 1, "next_at": next_at}}, f)

    def test_c1fe0551_listener_starts_retry(self):
        self.last(listener.utc(self.w.now - 1))
        self.run_for(120)
        self.assertEqual(self.sc.starts(), [["systemctl", "--user", "start", "--no-block", "opsctl-update.service"]])
        self.sc.active = False  # the pass ended without writing a new last.json
        self.run_for(120)
        self.assertEqual(len(self.sc.starts()), 1)

    def test_c1fe0551_a_named_instance_retries_on_the_default_instances_last_json(self):
        home = os.path.join(self.tmp.name, "home")
        L = self.make(systemctl=self.sc, device="me@pc", env={"PATH": "/bin", "HOME": home, "OPSCTL_INSTANCE": "hub",
                                                            "OPSCTL_STATE_DIR": self.sd})  # as instance.apply sets it
        self.last(listener.utc(self.w.now - 1))  # the hub's own sub-pass record: not the device's retry
        L._retry(self.w.now)
        self.assertEqual(self.sc.starts(), [])
        default = os.path.join(home, ".local", "state", "opsctl", "update")
        os.makedirs(default)
        with open(os.path.join(default, "last.json"), "w") as f:
            json.dump({"status": "deferred", "retry": {"attempt": 1, "next_at": listener.utc(self.w.now - 1)}}, f)
        L._retry(self.w.now)
        self.assertEqual(len(self.sc.starts()), 1)

    def test_c1fe0551_retry_waits_for_next_at_and_a_running_pass(self):
        self.last(listener.utc(self.w.now + 600))
        self.run_for(300)
        self.assertEqual(self.sc.starts(), [])
        self.sc.active = True
        self.run_for(400)
        self.assertEqual(self.sc.starts(), [])
        self.sc.active = False
        self.run_for(60)
        self.assertEqual(len(self.sc.starts()), 1)

    def test_no_claim_while_a_timer_pass_runs(self):
        self.sc.active = True
        self.w.create_commands(["d1"])
        self.run_for(300)
        self.assertNotIn(("claim_command",), self.hub.calls)
        self.assertEqual(self.w.commands[0]["state"], "pending")

    def test_hub_without_the_route_is_asked_again_after_an_hour(self):
        self.w.command_routes = False
        self.run_for(3500)
        self.assertEqual(len([c for c in self.hub.calls if c[0] == "claim_command"]), 1)
        self.run_for(200)
        self.assertEqual(len([c for c in self.hub.calls if c[0] == "claim_command"]), 2)
        self.assertEqual(self.sc.starts(), [])
        self.assertFalse(os.path.exists(self.pending))

    def test_leftover_pending_restarts_the_unit_on_start(self):
        os.makedirs(os.path.dirname(self.pending))
        with open(self.pending, "w") as f:
            json.dump({"command_id": "c9"}, f)
        self.run_for(5)
        self.assertEqual(len(self.sc.starts()), 1)
        self.assertIn("--no-block", self.sc.starts()[0])

    def test_pending_left_by_a_dead_pass_is_run_again_hourly(self):
        self.w.create_commands(["d1"])
        self.run_for(40)
        self.sc.active = False  # the pass died before it reported
        self.run_for(3500)
        self.assertEqual(len(self.sc.starts()), 2)
        self.sc.active = False
        self.run_for(3700)
        self.assertEqual(len(self.sc.starts()), 3)
        self.assertEqual(len([c for c in self.hub.calls if c[0] == "claim_command"]), 1)

    def test_without_systemctl_nothing_is_claimed(self):
        L = self.make()
        self.w.create_commands(["d1"])
        self.run_for(100, L=L)
        self.assertNotIn(("claim_command",), self.hub.calls)

    def board_job(self, device):
        jid = self.w.create_job("personal", "milosanokklis-debug/ops-controller", "update: %s needs attention" % device,
                                "repo tool: skipped_dirty", idempotency_key="update-%s-2026-11-25" % device)
        self.hub.set_flag(jid, "devops", "update needs attention")
        return jid

    def test_update_board_job_runs_devops_only_on_its_device(self):
        self.board_job("me@pc10")
        self.board_job("other@pc")
        self.run_for(100)
        self.assertEqual(self.launcher.launched, [])
        mine = self.board_job("me@pc")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=777))
        self.run_for(100)
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertEqual(self.launcher.launched[0][1]["OPSCTL_JOB_ID"], mine)

    def test_update_board_flag_gets_one_devops_then_helpmee(self):
        jid = self.w.create_job("personal", "milosanokklis-debug/ops-controller", "update: me@pc needs attention",
                                "step install ops-qol-agents failed", idempotency_key="update-me@pc-0123456789")
        self.hub.set_flag(jid, "devops", "kit update fix: step install ops-qol-agents failed")
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=780), FakeHandle(ticks=5, rc=0, pid=781))
        self.run_for(900)
        self.assertEqual([env["OPSCTL_ROLE"] for _, env in self.launcher.launched], ["devops"])
        f = self.w.active_flag(jid, "helpmee")
        self.assertTrue(f)
        self.assertIn("devops could not clear devops", f["reason"])

    def test_update_notice_job_runs_no_agent(self):
        jid = self.w.create_job("personal", "milosanokklis-debug/ops-controller", "update notices: me@pc",
                                "status notice", idempotency_key="update-notice-me@pc-2026-11-25T10:00:00Z")
        self.hub.set_flag(jid, "devops", "Kit update started on me@pc (trigger manual)")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=778))
        self.run_for(100)
        self.assertEqual(self.launcher.launched, [])

    def test_update_job_device_parse(self):
        self.assertEqual(listener.update_job_device({"title": "update: a@b needs attention"}), "a@b")
        self.assertEqual(listener.update_job_device({"idempotency_key": "update-a-b@c-d-2026-11-25"}), "a-b@c-d")
        self.assertEqual(listener.update_job_device({"idempotency_key": "update-a-b@c-d-0123456789"}), "a-b@c-d")
        self.assertIsNone(listener.update_job_device({"idempotency_key": "update-notice-a@b-2026-11-25T10:00:00Z"}))
        self.assertIsNone(listener.update_job_device({"title": "Dark mode"}))


if __name__ == "__main__":
    unittest.main()


class UpdateHoldTest(Case):
    def setUp(self):
        super().setUp()
        self.sc = FakeSystemctl()
        self.logs = []
        self.L = self.make(systemctl=self.sc, device="me@pc", log=self.logs.append)
        self.pending = os.path.join(self.sd, "update", "pending.json")

    def write_pending(self):
        os.makedirs(os.path.dirname(self.pending), exist_ok=True)
        with open(self.pending, "w") as f:
            json.dump({"command_id": "c1"}, f)

    def queue(self, tried=None):
        from opsctl.updater import merge_queue
        merge_queue(self.sd, add={"job_id": "j1", "repos": ["me/app"], "merged_at": "2026-12-03T00:00:00Z"})
        if tried is not None:
            self.L.merge_tried["j1"] = tried

    def test_unit_active_is_pending(self):
        self.sc.active = True
        self.assertTrue(self.L._update_pending(T0))

    def test_pending_file_is_pending_once_the_retry_is_due(self):
        self.write_pending()
        self.assertTrue(self.L._update_pending(T0))
        self.L.next_cmd = T0 + 100
        self.assertFalse(self.L._update_pending(T0))
        self.assertTrue(self.L._update_pending(T0 + 100))

    def test_merge_queue_head_is_pending_when_due_only(self):
        self.queue()
        self.assertTrue(self.L._update_pending(T0))
        self.L.merge_tried["j1"] = T0
        self.assertFalse(self.L._update_pending(T0 + 10))
        self.assertTrue(self.L._update_pending(T0 + 3600))

    def test_marker_file_is_pending(self):
        from opsctl.updater import marker_file
        os.makedirs(os.path.dirname(marker_file(self.sd)), exist_ok=True)
        with open(marker_file(self.sd), "w") as f:
            f.write("{}")
        self.assertTrue(self.L._update_pending(T0))

    def test_nothing_pending(self):
        self.assertFalse(self.L._update_pending(T0))

    def test_no_systemctl_no_pending(self):
        L = self.make()
        self.queue()
        self.write_pending()
        self.assertFalse(L._update_pending(T0))

    def test_builder_claim_held_while_unit_active_but_qualifier_claimed(self):
        self.sc.active = True
        self.approved()
        q = self.qualifying()
        self.run_for(10)
        self.assertNotIn(("claim", "approved"), [c[:2] for c in self.hub.calls])
        self.assertIn((q, "qualifier"), self.prepared)
        self.assertEqual(len([l for l in self.logs if "claims held" in l]), 1)

    def test_claims_resume_after_the_unit_ends(self):
        self.sc.active = True
        jid = self.approved()
        self.run_for(10)
        self.sc.active = False
        self.run_for(120)
        self.assertIn((jid, "builder"), self.prepared)
        self.assertEqual(len([l for l in self.logs if "claims resumed" in l]), 1)

    def test_claims_resume_after_a_gave_up_pass(self):
        self.queue(tried=T0)
        jid = self.approved()
        self.run_for(10)
        self.assertIn((jid, "builder"), self.prepared)

    def test_no_update_pending_claims_as_before(self):
        jid = self.approved()
        self.run_for(10)
        self.assertIn((jid, "builder"), self.prepared)
        self.assertEqual([l for l in self.logs if "claims" in l], [])


class BrokenLauncher:
    def __init__(self):
        self.launched = []

    def launch(self, cmd, env):
        raise FileNotFoundError("claude not found")


class RobustTest(Case):
    """Review fixes for step 5."""

    def test_AC_5_2_launch_failure_is_noted_not_fatal(self):
        jid = self.approved()
        L = self.make(launcher=BrokenLauncher())
        self.run_for(120, L=L)  # must not raise
        self.assertNotIn(jid, L.slots)
        self.assertIn(("complete", jid, "failed"), self.hub.calls)
        self.assertIn("claude not found", self.w.jobs[jid]["note"] or "")

    def test_tmpdir_failure_is_noted_not_fatal(self):
        jid = self.approved()
        os.makedirs(self.sd, exist_ok=True)
        open(os.path.join(self.sd, "tmp"), "w").close()
        self.run_for(120)
        self.assertNotIn(jid, self.L.slots)
        self.assertIn(("complete", jid, "failed"), self.hub.calls)

    def test_AC_5_7_restart_finds_agent_that_asked_while_down(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=304))
        self.run_for(10)
        self.hub.ask(jid, "q?")  # the agent asked, then exited while the listener was down
        L2 = self.make()
        self.run_for(30, L=L2)
        self.assertEqual(L2.slots[jid]["state"], "waiting")

    def test_AC_5_7_gone_pid_slot_is_renewed_past_the_lease(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=305))
        self.run_for(10)
        L2 = self.make()
        self.run_for(1300, L=L2)
        self.assertEqual(self.w.jobs[jid]["holder"], "d1")
        self.assertEqual(self.w.jobs[jid]["attempts"], 0)
        self.assertGreaterEqual(len([c for c in self.hub.calls if c == ("renew", jid)]), 20)


class HubLoadTest(Case):
    """D1 Free counts every row read: the poll asks for open jobs only, backs off when the hub fails."""

    def test_poll_asks_for_open_jobs_and_still_sees_a_closed_job_a_slot_holds(self):
        asked = []
        real = self.hub.jobs
        self.hub.jobs = lambda flag=None, state=None, open_only=False, progress_since=None: (
            asked.append(open_only), real(flag, state, open_only, progress_since))[1]
        done = self.approved()
        self.w.jobs[done]["state"] = "done"
        self.assertEqual(self.L._list_jobs(), [])
        self.assertEqual(asked, [True])
        self.L.slots[done] = {"role": "builder"}
        self.assertEqual([j["id"] for j in self.L._list_jobs()], [done])

    def test_an_old_hub_without_open_gets_the_full_list_and_is_not_asked_again(self):
        from opsctl.hub import HubError
        calls = []
        real = self.hub.jobs

        def old(flag=None, state=None, open_only=False, progress_since=None):
            calls.append(open_only)
            if open_only or progress_since is not None:
                raise HubError("422", 422, {})
            return real(flag, state, open_only)
        self.hub.jobs = old
        self.approved()
        self.assertEqual(len(self.L._list_jobs()), 1)
        self.assertEqual(len(self.L._list_jobs()), 1)
        # open=1 with progress_since (v3.33), open=1 alone, then every job; the next poll asks for every job only
        self.assertEqual(calls, [True, True, False, False])

    def test_a_failing_hub_is_polled_less_and_less(self):
        from opsctl.hub import HubError

        def boom(*a, **k):
            raise HubError("500", 500, {})
        self.hub.jobs = boom
        self.L.tick(T0)
        first = self.L.next_poll - T0
        self.L.tick(self.L.next_poll)
        self.assertGreater(self.L.next_poll - (T0 + first), first)
        self.assertLessEqual(self.L.next_poll - T0, 600)


class FreshQualifierTest(Case):
    """A later Qualifier stage (answers in, a restart) starts a new session seeded from the job, never --resume;
    a waiting Builder still resumes its session."""

    def script(self, scripts):
        from tests.agentsim import ScriptLauncher
        self.launcher = ScriptLauncher(self.hub, scripts)
        self.L = self.make(launcher=self.launcher)

    def answer_open(self, jid, text):
        for q in self.w.questions:
            if q["job_id"] == jid and q["answer"] is None:
                self.w.person_answer(q["id"], text)

    def test_answered_qualifier_starts_fresh(self):
        jid = self.qualifying()
        self.w.jobs[jid]["handoff"] = "# Earlier handoff\nStep A."
        self.script([("qualifier", lambda a: a.job("ask", "--text", "Should we buy the $20/month pro plan?"), 3),
                     ("qualifier", None, 3)])
        self.run_for(60)
        self.answer_open(jid, "No, stay on the free plan.")
        self.run_for(60)
        self.assertEqual(len(self.launcher.launched), 2)
        first, second = self.argv(0), self.argv(1)
        self.assertNotIn("--resume", second)
        self.assertNotEqual(self.flag_of(second, "--session-id"), self.flag_of(first, "--session-id"))
        text = self.launcher.launched[1][0].stdin
        self.assertIn("No, stay on the free plan.", text)
        self.assertIn("This is a fresh session", text)
        self.assertIn("Step A.", text)
        self.assertEqual(self.flag_of(second, "--model"), self.flag_of(first, "--model"))
        lines = [p["text"] for p in self.w.progress if p["job_id"] == jid]
        self.assertIn("qualifier started on this device (session %s, model %s)"
                      % (self.flag_of(second, "--session-id"), self.flag_of(second, "--model")), lines)

    def test_restarted_qualifier_starts_fresh(self):
        jid = self.qualifying()
        old = SIDS[40]
        self.w.jobs[jid].update(session_ref=old)
        self.w.progress.append({"job_id": jid, "text": "qualifier started on this device (session %s, model opus)"
                                % old, "step": None, "of": None})
        self.script([("qualifier", None, 3)])
        self.run_for(20)
        argv = self.argv(0)
        self.assertNotIn("--resume", argv)
        self.assertNotEqual(self.flag_of(argv, "--session-id"), old)
        self.assertEqual(self.flag_of(argv, "--model"), "opus")
        self.assertIn("This is a fresh session", self.launcher.launched[0][0].stdin)

    def test_answered_builder_still_resumes(self):
        jid = self.approved()

        def answers(a):
            q = [q for q in json.loads(a.job("show"))["questions"] if q["answer"] is None][0]
            a.job("answer", "--question", q["id"], "--text", "Use the blue one.")

        self.script([("ops-builder", lambda a: a.job("ask", "--text", "Blue or green toggle?"), 3),
                     ("bigbosssteven", answers, 3), ("ops-builder", None, 10 ** 6)])
        self.run_for(200)
        self.assertEqual(len(self.launcher.launched), 3)
        self.assertEqual(self.flag_of(self.argv(2), "--resume"), self.flag_of(self.argv(0), "--session-id"))


class NoRepoJobTest(Case):
    def test_a_qualifier_starts_on_a_job_without_a_repo(self):
        jid = self.w.create_job("personal", None, "Dark mode", "Add a toggle")
        self.w.submit(jid)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=101))
        self.run_for(5)
        self.assertEqual(self.prepared, [(jid, "qualifier")])
        self.assertIn("Repo: (none: the Qualifier picks it)", self.launcher.launched[0][0].stdin)
        notes = [p["text"] for p in self.w.progress if p["job_id"] == jid]
        self.assertTrue(any(t.startswith("qualifier started") and "repo" not in t for t in notes), notes)

    def test_no_builder_starts_on_an_approved_job_without_a_repo(self):
        jid = self.approved(repo=None)
        self.run_for(5)
        self.assertEqual(self.launcher.launched, [])
        self.assertEqual(self.prepared, [])
        flags = [f["reason"] for f in self.w.flags if f["job_id"] == jid and f["kind"] == "devops"]
        self.assertTrue(any("no main repo" in r for r in flags), flags)


class WaitingBuilderRecheckTest(Case):
    """A Builder waiting on an owner question for over an hour: green PR resumes it once, red PR gets devops."""
    URL = "https://github.com/me/app/pull/176"

    def setUp(self):
        from tests.test_ci_watch import FakeGh
        self.gh = FakeGh()
        super().setUp()

    def make(self, **kw):
        kw.setdefault("gh", self.gh)
        return super().make(**kw)

    def waiting(self, checks, report=True):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=20, rc=0, pid=501), FakeHandle(ticks=10 ** 6, pid=502))
        self.run_for(10)
        if report:
            self.hub.progress(jid, "PR opened", pr_url=self.URL)
        self.hub.ask(jid, "merge is blocked. Merge with --admin?", audience="owner")
        self.gh.views[self.URL] = {"state": "OPEN", "headRefName": "ops/%s" % jid, "headRefOid": "a" * 40,
                                   "baseRefName": "main", "isCrossRepository": False, "mergeable": "MERGEABLE",
                                   "statusCheckRollup": checks}
        self.run_for(30)
        self.assertEqual(self.L.slots[jid]["state"], "waiting")
        return jid

    def devops(self, jid):
        return [f for f in self.w.flags if f["job_id"] == jid and f["kind"] == "devops"]

    def test_2cc83fc1_waiting_builder_green_pr_is_relaunched_once(self):
        from tests.test_ci_watch import GREEN
        jid = self.waiting(GREEN)
        self.run_for(61 * 60)
        self.assertEqual(len(self.launcher.launched), 2)
        self.assertIn("checks are green; merge it normally (no --admin)", self.launcher.launched[1][0].stdin)
        self.assertTrue(any(p["text"].startswith("listener:") and self.URL in p["text"]
                            for p in self.w.progress if p["job_id"] == jid))
        self.assertTrue(self.w.open_questions(jid), "the owner question must stay open")
        self.run_for(40 * 60)
        self.assertEqual(len(self.launcher.launched), 2)
        self.assertEqual(self.devops(jid), [])

    def test_2cc83fc1_waiting_builder_red_pr_gets_devops(self):
        from tests.test_ci_watch import RED
        jid = self.waiting(RED)
        self.run_for(61 * 60)
        builders = [c for c, _ in self.launcher.launched if agent_of(c) == "ops-builder"]
        self.assertEqual(len(builders), 1)
        flags = self.devops(jid)
        self.assertEqual(len(flags), 1, flags)
        self.assertIn(self.URL, flags[0]["reason"])
        self.run_for(150 * 60)
        self.assertEqual(len(self.devops(jid)), 1)
        self.assertEqual(len([c for c in self.hub.calls if c[:3] == ("set_flag", jid, "devops")]), 1)

    def test_2cc83fc1_waiting_builder_pending_pr_does_nothing(self):
        from tests.test_ci_watch import PENDING
        jid = self.waiting(PENDING)
        self.run_for(90 * 60)
        self.assertEqual((len(self.launcher.launched), self.devops(jid)), (1, []))
        self.assertEqual(self.L.slots[jid]["state"], "waiting")

    def test_2cc83fc1_waiting_builder_short_wait_does_nothing(self):
        from tests.test_ci_watch import RED
        jid = self.waiting(RED)
        self.run_for(30 * 60)
        self.assertEqual((len(self.launcher.launched), self.devops(jid)), (1, []))
        self.assertEqual(self.L.slots[jid]["state"], "waiting")

    def closed_pr_does_nothing(self, checks):
        jid = self.waiting(checks)
        self.gh.views[self.URL]["state"] = "CLOSED"
        self.run_for(61 * 60)
        builders = [c for c, _ in self.launcher.launched if agent_of(c) == "ops-builder"]
        self.assertEqual((len(builders), self.devops(jid)), (1, []))

    def test_2cc83fc1_waiting_builder_closed_green_pr_does_nothing(self):
        from tests.test_ci_watch import GREEN
        self.closed_pr_does_nothing(GREEN)

    def test_2cc83fc1_waiting_builder_closed_red_pr_does_nothing(self):
        from tests.test_ci_watch import RED
        self.closed_pr_does_nothing(RED)

    def test_2cc83fc1_waiting_builder_closed_pr_and_open_green_pr_is_relaunched(self):
        from tests.test_ci_watch import GREEN
        jid = self.waiting(GREEN, report=False)
        old = "https://github.com/me/app/pull/175"
        self.gh.views[old] = dict(self.gh.views[self.URL], state="CLOSED")
        row = {"state": "OPEN", "headRefName": "ops/%s" % jid, "headRefOid": "a" * 40, "isCrossRepository": False,
               "mergedAt": None}
        self.gh.listed = [dict(row, url=old, state="CLOSED"), dict(row, url=self.URL)]
        self.run_for(61 * 60)
        self.assertEqual(len(self.launcher.launched), 2)

    def test_2cc83fc1_waiting_builder_pr_found_by_branch_is_posted(self):
        from tests.test_ci_watch import PENDING
        jid = self.waiting(PENDING, report=False)
        self.gh.listed = [{"url": self.URL, "state": "OPEN", "headRefName": "ops/%s" % jid,
                           "headRefOid": "a" * 40, "isCrossRepository": False, "mergedAt": None}]
        self.run_for(61 * 60)
        self.assertEqual(self.w.jobs[jid]["pr_url"], self.URL)
        self.assertEqual(len([p for p in self.w.progress if p["job_id"] == jid and p["text"] == "listener: PR found"]), 1)

    def red_with_devops(self):
        """A waiting Builder whose red PR got the devops flag, and the handle of the running Devops."""
        from tests.test_ci_watch import RED
        jid = self.waiting(RED)
        devops = self.launcher.handles[0]
        self.run_for(61 * 60)
        self.assertEqual((len(self.launcher.launched), len(self.devops(jid))), (2, 1))
        return jid, devops

    def devops_done(self, jid, devops):
        self.hub.clear_flag(jid, "devops")
        devops.ticks = 0

    def turn_green(self):
        from tests.test_ci_watch import GREEN
        self.gh.views[self.URL]["statusCheckRollup"] = GREEN

    def builders(self):
        return [c for c, _ in self.launcher.launched if agent_of(c) == "ops-builder"]

    def test_f0fc176b_red_then_green_resumes_builder_once(self):
        jid, devops = self.red_with_devops()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=503))
        self.turn_green()
        self.devops_done(jid, devops)
        self.run_for(31 * 60)
        self.assertEqual(len(self.builders()), 2)
        self.assertIn("checks are green", self.builders()[1].stdin)
        self.run_for(3 * 3600)
        self.assertEqual(len(self.builders()), 2)
        self.assertTrue(self.w.open_questions(jid), "the owner question must stay open")

    def test_f0fc176b_green_waits_for_devops(self):
        self.L._devops = lambda *a: None  # no Devops run, so each hold is seen on its own
        from tests.test_ci_watch import GREEN
        jid = self.waiting(GREEN)
        self.hub.set_flag(jid, "devops", "other")
        self.run_for(90 * 60)
        self.assertEqual(len(self.builders()), 1, "held by the flag")
        self.hub.clear_flag(jid, "devops")
        self.L.aux["%s:devops" % jid] = {"job_id": jid, "role": "devops"}
        self.run_for(40 * 60)
        self.assertEqual(len(self.builders()), 1, "held by the live Devops run")
        del self.L.aux["%s:devops" % jid]
        request = os.path.join(self.L.state_dir, "requests", "%s.json" % jid)
        os.makedirs(os.path.dirname(request), exist_ok=True)
        with open(request, "w") as f:
            json.dump({"job_id": jid}, f)
        self.run_for(40 * 60)
        self.assertEqual(len(self.builders()), 1, "held by the queued restart request")
        os.remove(request)
        self.run_for(10 * 60)
        self.assertEqual(len(self.builders()), 2)

    def test_f0fc176b_still_red_after_clear_flags_once(self):
        jid, devops = self.red_with_devops()
        self.devops_done(jid, devops)
        self.run_for(3 * 3600)
        self.assertEqual(len([c for c in self.hub.calls if c[:3] == ("set_flag", jid, "devops")]), 1)
        self.assertEqual(len(self.builders()), 1)

    def draft_does_nothing(self, checks, mergeable="MERGEABLE"):
        jid = self.waiting(checks)
        self.gh.views[self.URL].update(isDraft=True, mergeable=mergeable)
        self.run_for(61 * 60)
        self.assertEqual((len(self.builders()), self.devops(jid)), (1, []))

    def test_0cb38920_conflicting_draft_does_nothing(self):
        from tests.test_ci_watch import GREEN
        self.draft_does_nothing(GREEN, mergeable="CONFLICTING")

    def test_0cb38920_red_draft_does_nothing(self):
        from tests.test_ci_watch import RED
        self.draft_does_nothing(RED)

    def test_0cb38920_green_draft_does_nothing(self):
        from tests.test_ci_watch import GREEN
        self.draft_does_nothing(GREEN)

    def beside_draft(self, checks):
        """A waiting Builder with a ready PR (self.URL, `checks`) and a green draft beside it."""
        from tests.test_ci_watch import GREEN
        jid = self.waiting(checks, report=False)
        draft = "https://github.com/me/app/pull/177"
        self.gh.views[draft] = dict(self.gh.views[self.URL], isDraft=True, statusCheckRollup=GREEN)
        row = {"state": "OPEN", "headRefName": "ops/%s" % jid, "headRefOid": "a" * 40, "isCrossRepository": False,
               "mergedAt": None}
        self.gh.listed = [dict(row, url=draft), dict(row, url=self.URL)]
        self.run_for(61 * 60)
        return jid

    def test_0cb38920_green_pr_beside_green_draft_does_not_resume(self):
        from tests.test_ci_watch import GREEN
        jid = self.beside_draft(GREEN)
        self.assertEqual((len(self.builders()), self.devops(jid)), (1, []))

    def test_0cb38920_red_pr_beside_draft_gets_devops(self):
        from tests.test_ci_watch import RED
        jid = self.beside_draft(RED)
        flags = self.devops(jid)
        self.assertEqual(len(flags), 1, flags)
        self.assertIn("PR %s CI red" % self.URL, flags[0]["reason"])

    def test_0cb38920_red_draft_that_becomes_ready_gets_devops(self):
        from tests.test_ci_watch import RED
        jid = self.waiting(RED)
        self.gh.views[self.URL]["isDraft"] = True
        self.run_for(61 * 60)
        self.assertEqual(self.devops(jid), [])
        self.gh.views[self.URL]["isDraft"] = False
        self.run_for(31 * 60)
        self.assertEqual(len(self.devops(jid)), 1)

    def test_0cb38920_draft_that_becomes_ready_resumes_builder(self):
        from tests.test_ci_watch import GREEN
        jid = self.waiting(GREEN)
        self.gh.views[self.URL]["isDraft"] = True
        self.run_for(61 * 60)
        self.assertEqual(len(self.builders()), 1)
        self.gh.views[self.URL]["isDraft"] = False
        self.run_for(31 * 60)
        self.assertEqual(len(self.builders()), 2)


class LocalBuilderSlotTest(Case):
    def slot(self, jid, agent, state="running", repo="me/app"):
        self.L.slots[jid] = {"job_id": jid, "role": "builder", "state": state, "agent": agent, "pid": None,
                             "repos": [repo], "branch": "ops/%s" % jid}

    def test_3bcfd613_local_builder_not_counted(self):
        self.slot("r1", "ops-builder", repo="me/a")
        self.slot("r2", "ui-layout", repo="me/b")
        self.slot("l1", "local-builder")
        self.assertFalse(self.L._build_room())
        del self.L.slots["r2"]
        self.assertTrue(self.L._build_room())
        self.slot("l2", "local-builder", state="queued")
        self.assertEqual(self.L._of("builder", "running", "queued"), ["r1"])
        self.assertTrue(self.L._build_room("l1"))
        self.assertTrue(self.L._repo_room("x", ["me/app"], "ops/l1"))


class LocalBuilderClaimTest(Case):
    """Full build slots (max_builds Builders running, max_builds held): an approved local-builder still starts."""

    def full(self, logs=None):
        self.L = self.make(max_builds=2, max_builds_per_repo=1, **({"log": logs.append} if logs is not None else {}))
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, pid=301 + i) for i in range(4)])
        self.approved(repo="me/a")
        self.approved(repo="me/b")
        self.run_for(35)
        for repo in ("me/a", "me/b"):
            jid = self.approved(repo=repo, path="held")
            self.L._queue(jid, self.hub.claim_stage("approved"), self.w.now)
        self.assertEqual((len(self.L._of("builder", "running")), len(self.L._of("builder", "queued"))), (2, 2))
        self.repo_job = self.approved(repo="me/c")
        self.local = self.approved(repo="me/a", path="docs", agent="local-builder")
        self.hub.calls.clear()

    def test_3bcfd613_local_builder_claimed_when_full(self):
        self.full()
        self.run_for(35)
        self.assertIn(("claim", "approved", "agent", "local-builder"), self.hub.calls)
        self.assertNotIn(("claim", "approved"), self.hub.calls)
        self.assertEqual(self.L.slots[self.local]["state"], "running")
        self.assertEqual(self.flag_of(self.argv(2), "--agent"), "local-builder")
        self.assertEqual(self.w.jobs[self.repo_job]["state"], "approved")
        self.assertNotIn(self.repo_job, self.L.slots)
        self.assertEqual(len(self.launcher.launched), 3)

    def test_3bcfd613_no_filtered_claim_without_a_local_builder(self):
        self.full()
        self.w.jobs[self.local]["state"] = "cancelled"
        self.run_for(35)
        self.assertEqual([c for c in self.hub.calls if c[0] == "claim" and c[1] == "approved"], [])

    def test_3bcfd613_hub_error_on_filtered_claim_only_logs(self):
        from opsctl.hub import HubError
        logs = []
        self.full(logs)

        def refuse(stage, exclude_projects=False, agent=None, exclude_repos=()):
            raise HubError("POST /queue/claim: 422 bad_body", 422, {"error": "bad_body"})
        self.hub.claim_stage = refuse
        self.run_for(35)
        self.assertIn("claim approved failed: POST /queue/claim: 422 bad_body", logs)
        self.assertNotIn(self.local, self.L.slots)
        self.assertEqual(len(self.launcher.launched), 2)

    def test_3bcfd613_old_hub_ignores_agent_and_the_job_is_held(self):
        self.full()
        claim = self.hub.claim_stage
        self.hub.claim_stage = lambda stage, exclude_projects=False, agent=None, exclude_repos=(): claim(stage, exclude_projects)
        self.run_for(35)
        self.assertEqual(self.L.slots.get(self.repo_job, {}).get("state"), "queued")
        self.assertEqual(len(self.launcher.launched), 2)

    def test_3bcfd613_old_hub_stops_filtered_claims_after_one_reply(self):
        logs = []
        self.full(logs)
        claim, asked = self.hub.claim_stage, []

        def old_hub(stage, exclude_projects=False, agent=None, exclude_repos=()):
            asked.append(agent)
            return claim(stage, exclude_projects)
        self.hub.claim_stage = old_hub
        self.run_for(100)
        self.assertEqual(asked, ["local-builder"])
        self.assertEqual(len(self.L._of("builder", "queued")), 3)
        self.assertEqual(len([m for m in logs if "ignores the claim agent" in m]), 1)


class UnclaimedLogTest(Case):
    """An approved job the listener does not claim gets one log line naming it and why, once per reason."""

    def setUp(self):
        super().setUp()
        self.sc = FakeSystemctl()
        self.logs = []
        self.L = self.make(systemctl=self.sc, device="me@pc", log=self.logs.append)

    def lines(self, jid):
        return [m for m in self.logs if jid in m and "not claimed" in m]

    def test_13917710_update_hold_logs_the_job_once(self):
        self.sc.active = True
        jid = self.approved()
        self.run_for(70)
        lines = self.lines(jid)
        self.assertEqual(len(lines), 1, self.logs)
        self.assertIn("update", lines[0])

    def test_13917710_empty_claim_logs_the_job_once(self):
        jid = self.approved()
        self.hub.claim_stage = lambda stage, **kw: None
        self.run_for(70)
        lines = self.lines(jid)
        self.assertEqual(len(lines), 1, self.logs)
        self.assertIn("hub", lines[0])

    def test_13917710_a_new_reason_logs_again(self):
        self.sc.active = True
        jid = self.approved()
        self.run_for(40)
        self.sc.active = False
        self.hub.claim_stage = lambda stage, **kw: None
        self.run_for(70)
        self.assertEqual(len(self.lines(jid)), 2, self.logs)


class UnslottedFlagTest(Case):
    """A stalled flag on an approved job no device holds (a lease left from a lost claim) reaches Devops."""

    def test_13917710_stalled_flag_on_an_approved_job_with_a_stale_lease_reaches_devops(self):
        sc = FakeSystemctl()
        sc.active = True  # an update hold keeps the job unclaimed
        self.L = self.make(systemctl=sc, device="me@pc")
        jid = self.approved()
        self.w.jobs[jid].update(holder="d2", lease_expires_at=self.w.now + 10 ** 6)  # the hub never expires an approved job's lease
        self.hub.set_flag(jid, "stalled", "approved for 57 min and nobody picked it up")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=711))
        self.run_for(40)
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertEqual(self.flag_of(self.argv(0), "--agent"), "devops")


class BrowserQuestionTest(Case):
    """A Devops run that asked the owner from the lane browser (HELPMEE (browser ...)) waits, then goes on once."""

    def start(self, asks):
        """A Builder and a Devops run; asks(jid) happens while Devops runs."""
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=801), *[FakeHandle(ticks=50, pid=802 + i) for i in range(4)])
        self.run_for(10)
        self.hub.set_flag(jid, "devops", "a new token is needed")
        self.run_for(32)
        self.assertEqual(self.runs(), 1)
        self.w.now += 1
        asks(jid)
        return jid

    def runs(self):
        return [agent_of(c) for c, _ in self.launcher.launched].count("devops")

    def ask(self, jid, text="HELPMEE (browser confirm): Click 'Create'?"):
        self.hub.ask(jid, text, audience="owner")
        return self.w.questions[-1]["id"]

    def test_no_run_and_no_try_while_open_then_one_run_with_the_answer(self):
        jid = self.start(self.ask)
        self.run_for(200)
        self.assertEqual(self.runs(), 1)
        tries = {k: v for k, v in self.L.tries.items() if k.startswith("devops:")}
        self.assertEqual(list(tries.values()), [1])
        self.w.person_answer(self.w.questions[-1]["id"], "yes, go on")
        self.run_for(32)
        self.assertEqual(self.runs(), 2)
        self.assertIn("yes, go on", self.launcher.launched[-1][0].stdin)
        self.assertEqual({k: v for k, v in self.L.tries.items() if k.startswith("devops:")}, tries)
        self.assertEqual(self.w.active_flag(jid, "helpmee"), None)

    def test_the_answer_starts_devops_once(self):
        self.start(self.ask)
        self.run_for(30)
        self.w.person_answer(self.w.questions[-1]["id"], "yes")
        self.run_for(400)
        browser = [v for k, v in self.L.tries.items() if k.startswith("devops-browser:")]
        self.assertEqual(browser, [1])

    def test_a_helpmee_flag_in_place_of_the_question_waits_too_and_is_no_confirmation(self):
        jid = self.start(lambda j: self.hub.set_flag(j, "helpmee", "HELPMEE (browser sign-in): github.com/login"))
        self.run_for(200)
        self.assertEqual(self.runs(), 1)
        self.w.person_clear_flag(jid, "helpmee")
        self.run_for(32)
        self.assertEqual(self.runs(), 2)
        self.assertIn("never a confirmation", self.launcher.launched[-1][0].stdin)

    def test_a_newer_flag_waits_for_an_open_question_and_gets_its_answer(self):
        jid = self.start(self.ask)
        self.w.now += 5
        self.hub.set_flag(jid, "stalled", "no heartbeat")
        self.run_for(200)
        self.assertEqual(self.runs(), 1)
        self.w.person_answer(self.w.questions[-1]["id"], "yes, go on")
        self.run_for(32)
        self.assertEqual(self.runs(), 2)
        self.assertIn("yes, go on", self.launcher.launched[-1][0].stdin)

    def test_an_older_answer_does_not_touch_a_new_flag(self):
        jid = self.start(self.ask)
        self.w.person_answer(self.w.questions[-1]["id"], "yes")
        self.w.active_flag(jid, "devops")["cleared_at"] = self.w.now
        self.run_for(60)
        n = self.runs()
        self.hub.set_flag(jid, "devops", "something else")
        self.run_for(32)
        self.assertEqual(self.runs(), n + 1)
        self.assertEqual([k for k in self.L.tries if k.startswith("devops-browser:")], [])

    def test_other_owner_questions_change_nothing(self):
        self.start(lambda j: self.ask(j, "HELPMEE: which plan?"))
        self.run_for(60)
        self.assertEqual(self.runs(), 2)
