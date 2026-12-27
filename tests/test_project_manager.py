"""The project-manager trigger: faults() on a fetched project, and the listener's limits (one run per fault, one per
project at a time, 6 per project per UTC day, none for a capped project). Memhub3 and a fake launcher."""
import unittest

from opsctl.listen.project_scribe import JOB_KEYS, PROJECT_EVERY
from opsctl.usage import utc
from tests.fakes import FakeHandle
from tests.test_listener import Case
from tests.test_login_hold import SIGNED_IN, LoginLauncher, Probes, expired

try:
    from opsctl.listen import project_manager as pm
except ImportError:
    pm = None

NOW = 1797400000  # 2026-12-15T...Z
H = 3600


def project(drive="plan", state="active", sections=(), jobs=()):
    return {"id": "p1", "drive": drive, "state": state, "sections": list(sections), "jobs": list(jobs)}


def section(key, state, job=None):
    return {"key": key, "state": state, "tries": 1, "job": {"id": job["id"], "state": job["state"]} if job else None}


def job(jid, state, idle_h=0.0, flags=(), open_questions=0, role="section"):
    return {"id": jid, "state": state, "flags": list(flags), "open_questions": open_questions, "project_role": role,
            "last_activity_at": utc(NOW - idle_h * H)}


def keys(p, now=NOW, since=None):
    return [k for k, _ in pm.faults(p, now, {} if since is None else since)]


class Faults(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(pm, "opsctl.listen.project_manager is missing")

    def test_a_failed_section_under_plan_is_a_fault_but_a_dead_auto_job_the_hub_retries_is_not(self):
        j = job("j1", "failed")
        self.assertIn("failed:j1", keys(project(sections=[section("a", "failed", j)], jobs=[j])))
        dead = job("j2", "dead")
        auto = project(drive="auto", sections=[section("a", "failed", dead)], jobs=[dead])
        self.assertEqual([k for k in keys(auto) if k.startswith("failed:")], [])
        gave_up = job("j2", "dead", flags=["helpmee"])
        auto = project(drive="auto", sections=[section("a", "failed", gave_up)], jobs=[gave_up])
        self.assertIn("failed:j2", keys(auto))
        cancelled = job("j3", "cancelled")
        auto = project(drive="auto", sections=[section("a", "failed", cancelled)], jobs=[cancelled])
        self.assertIn("failed:j3", keys(auto))

    def test_an_active_job_idle_7_hours_is_stalled_unless_it_waits_on_the_owner(self):
        j = job("j1", "building", idle_h=7)
        got = keys(project(sections=[section("a", "active", j)], jobs=[j]))
        self.assertIn("stalled:j1:%s" % j["last_activity_at"], got)
        for waiting in (job("j1", "building", idle_h=7, open_questions=1), job("j1", "building", idle_h=7, flags=["question"]),
                        job("j1", "building", idle_h=7, flags=["helpmee"]), job("j1", "awaiting_approval", idle_h=7),
                        job("j1", "building", idle_h=5)):
            got = keys(project(sections=[section("a", "active", waiting)], jobs=[waiting]))
            self.assertFalse([k for k in got if k.startswith("stalled:")], waiting)

    def test_stuck_only_on_the_second_poll_30_minutes_apart(self):
        p = project(sections=[section("a", "ready"), section("b", "blocked")])
        since = {}
        self.assertFalse([k for k in keys(p, NOW, since) if k.startswith("stuck:")])
        self.assertFalse([k for k in keys(p, NOW + 1700, since) if k.startswith("stuck:")])
        self.assertIn("stuck:p1:%s" % utc(NOW)[:10], keys(p, NOW + 1800, since))
        running = project(sections=[section("a", "active", job("j1", "building")), section("b", "blocked")])
        keys(running, NOW + 1900, since)
        self.assertFalse([k for k in keys(p, NOW + 2000, since) if k.startswith("stuck:")])
        done = project(sections=[section("a", "done", job("j1", "done")), section("b", "skipped")])
        self.assertFalse([k for k in keys(done, NOW, {"p1": NOW - 9999}) if k.startswith("stuck:")])

    def test_a_failed_section_is_never_stuck_the_failed_fault_or_the_hubs_retry_owns_it(self):
        dead = job("j2", "dead")
        auto = project(drive="auto", sections=[section("a", "failed", dead), section("b", "blocked")], jobs=[dead])
        self.assertEqual([k for k in keys(auto, NOW + 3600, {"p1": NOW}) if k.startswith("stuck:")], [])
        failed = job("j1", "failed")
        plan = project(sections=[section("a", "failed", failed), section("b", "blocked")], jobs=[failed])
        self.assertEqual([k.split(":")[0] for k in keys(plan, NOW + 3600, {"p1": NOW})], ["failed"])

    def test_one_review_per_project_per_utc_day_once_something_merged(self):
        self.assertEqual(keys(project(jobs=[job("plan", "done", role="plan")])), [])
        p = project(sections=[section("a", "done", job("j1", "done")), section("b", "active", job("j2", "building"))])
        day1 = [k for k in keys(p) if k.startswith("review:")]
        self.assertEqual(day1, ["review:p1:%s" % utc(NOW)[:10]])
        self.assertEqual([k for k in keys(p, NOW + 60) if k.startswith("review:")], day1)
        self.assertNotEqual([k for k in keys(p, NOW + 86400) if k.startswith("review:")], day1)
        self.assertEqual(keys(project(state="paused", sections=p["sections"])), [])

    def test_auto_failed_section_same_poll(self):
        dead = dict(job("j2", "dead", idle_h=0.1), auto_retries=1)
        auto = project(drive="auto", sections=[section("a", "failed", dead)], jobs=[dead])
        self.assertIn("dead:j2:1", keys(auto))
        failed = job("j3", "failed")
        self.assertIn("failed:j3", keys(project(drive="auto", sections=[section("a", "failed", failed)], jobs=[failed])))
        idle = job("j1", "building", idle_h=1)
        self.assertEqual(keys(project(sections=[section("a", "active", idle)], jobs=[idle])), [])

    def test_auto_stalls_after_2_hours_and_is_stuck_after_one_project_poll(self):
        j = job("j1", "building", idle_h=2.1)
        self.assertIn("stalled:j1:%s" % j["last_activity_at"], keys(project(drive="auto", sections=[section("a", "active", j)], jobs=[j])))
        self.assertEqual(keys(project(sections=[section("a", "active", j)], jobs=[j])), [])
        since = {}
        for drive, want in (("auto", True), ("plan", False)):
            p = dict(project(drive=drive, sections=[section("a", "ready")]), id="p-" + drive)
            keys(p, NOW, since)
            got = [k for k in keys(p, NOW + PROJECT_EVERY, since) if k.startswith("stuck:")]
            self.assertEqual(bool(got), want, drive)

    def test_verify_fault(self):
        a, b = job("j1", "done"), job("j2", "done", role="change")
        p = dict(project(drive="auto", sections=[section("a", "done", a), section("b", "skipped")], jobs=[a, b]),
                 verify_requested_at="2026-12-15T00:00:00.000Z")
        got = [k for k in keys(p) if k.startswith("verify:")]
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith("verify:p1:"))
        building = job("j3", "building", role="change")
        self.assertEqual([k for k in keys(dict(p, jobs=[a, b, building])) if k.startswith("verify:")], [])
        fixed = job("j3", "done", role="change")
        again = [k for k in keys(dict(p, jobs=[a, b, fixed])) if k.startswith("verify:")]
        self.assertEqual(len(again), 1)
        self.assertNotEqual(again, got)
        self.assertEqual([k for k in keys(dict(p, verify_requested_at=None)) if k.startswith("verify:")], [])
        self.assertEqual([k for k in keys(dict(p, drive="plan")) if k.startswith("verify:")], [])
        self.assertNotEqual([k for k in keys(p, now=NOW + 86400) if k.startswith("verify:")], got)


SECS = [{"key": "a", "title": "A", "summary": "do a", "repo": "me/app"},
        {"key": "b", "title": "B", "summary": "do b", "repo": "me/app", "depends_on": ["a"]}]


class ManagerListener(Case):
    def setUp(self):
        super().setUp()
        self.assertIsNotNone(pm, "opsctl.listen.project_manager is missing")
        self.pid = self.w.create_project("personal", "Big", ["me/app"], state="active", sections=SECS)
        self.plan = self.w.create_job("personal", "me/app", "Plan", "p", project_id=self.pid, project_role="plan",
                                      state="done")
        self.launcher.add(*[FakeHandle(ticks=5, rc=0, pid=100 + i) for i in range(20)])

    def fail_section(self, key="a"):
        jid = self.w.create_job("personal", "me/app", "Sec", "p", project_id=self.pid, project_role="section",
                                section_key=key, state="failed")
        for s in self.w.projects[self.pid]["sections"]:
            if s["key"] == key:
                s["job_id"] = jid
        return jid

    def managers(self):
        return [(c, e) for c, e in self.launcher.launched if c.argv[c.argv.index("--agent") + 1] == "project-manager"]

    def test_one_run_per_fault_on_the_plan_job_with_the_trigger(self):
        jid = self.fail_section()
        self.run_for(3 * PROJECT_EVERY + 5)
        runs = self.managers()
        self.assertEqual(len(runs), 1)
        cmd, env = runs[0]
        self.assertEqual((env["OPSCTL_JOB_ID"], env["OPSCTL_ROLE"]), (self.plan, "manager"))
        self.assertEqual(cmd.argv[cmd.argv.index("--model") + 1], "opus")
        self.assertIn("failed:%s" % jid, cmd.stdin)

    def test_at_most_6_runs_per_project_per_day(self):
        self.run_for(1)  # the first tick adopts the saved state
        self.L.manager_runs[self.pid] = [utc(self.w.now)[:10], pm.RUNS_PER_DAY]
        self.queue("manager:review:%s:%s" % (self.pid, utc(self.w.now)[:10]), auto=False)
        self.run_for(2 * PROJECT_EVERY + 5)
        self.assertEqual(self.managers(), [])

    def queue(self, key, auto=True, **kw):
        """A fault the scan queued, as _manager_check does (first=True: as _manager_first does)."""
        plan = self.w.jobs[self.plan]
        self.L.manager_q[key] = dict(kw, job={k: plan.get(k) for k in JOB_KEYS}, trigger="Fault %s: x" % key[8:], auto=auto)

    def capped(self):
        self.w.projects[self.pid]["drive"] = "auto"
        self.run_for(1)
        self.L.manager_runs[self.pid] = [utc(self.w.now)[:10], pm.AUTO_RUNS_PER_DAY]

    def test_S3d_the_cap_ask_waits_for_a_leftover_claude_sign_in_helpmee(self):
        probes = Probes(self.tmp.name, self.w)
        self.launcher = LoginLauncher(probes)
        self.launcher.add(expired(1), *[FakeHandle(ticks=5, pid=100 + i) for i in range(5)])
        self.L = self.make()
        self.capped()
        self.L.manager_runs = {}
        self.queue("manager:stalled:j8:2026-12-15T00:00:00Z")
        self.run_for(120)
        self.assertIn("Claude login", self.w.active_flag(self.plan, "helpmee")["reason"])
        probes.answer = SIGNED_IN
        self.run_for(120)
        self.assertIsNone(self.L.login_hold)
        day = utc(self.w.now)[:10]
        self.L.manager_runs = {self.pid: [day, pm.AUTO_RUNS_PER_DAY],
                               "recovery:%s" % self.pid: [day, pm.RECOVERY_RUNS_PER_DAY]}
        self.queue("manager:stalled:j9:2026-12-15T00:00:00Z")
        self.hub.calls.clear()
        self.run_for(600)
        self.assertEqual([c for c in self.hub.calls if c == ("set_flag", self.plan, "helpmee")], [])
        self.assertLessEqual(len([c for c in self.hub.calls if c[:2] == ("job", self.plan)]), 1)
        self.w.person_clear_flag(self.plan, "helpmee")
        self.run_for(3600)
        self.assertEqual(utc(self.w.now)[:10], day)
        self.assertIn("daily cap hit", (self.w.active_flag(self.plan, "helpmee") or {"reason": "none"})["reason"])

    def test_a_stalled_fault_at_the_daily_cap_runs_on_the_recovery_allowance(self):
        self.capped()
        self.queue("manager:stalled:j9:2026-12-15T00:00:00Z")
        self.run_for(60)
        runs = self.managers()
        self.assertEqual(len(runs), 1)
        self.assertIn("stalled:j9", runs[0][0].stdin)

    def test_both_allowances_used_keep_the_fault_queued_and_tell_the_owner_once(self):
        self.capped()
        keys = ["manager:stalled:j%d:2026-12-15T00:00:00Z" % i for i in range(getattr(pm, "RECOVERY_RUNS_PER_DAY", 6) + 2)]
        for k in keys:
            self.queue(k)
        self.run_for(40 * len(keys))
        self.assertEqual(getattr(pm, "RECOVERY_RUNS_PER_DAY", None), 6)
        self.assertEqual(len(self.managers()), 6)
        left = [k for k in keys if k in self.L.manager_q]
        self.assertEqual(len(left), 2)
        self.assertFalse([k for k in left if k in self.L.tries])
        flags = [f for f in self.w.flags if f["job_id"] == self.plan and f["kind"] == "helpmee"]
        self.assertEqual(len(flags), 1, flags)
        waiting = [k for k in self.L.manager_q if not k.startswith("manager:review:")]  # the scan's stuck: fault too
        self.assertTrue(flags[0]["reason"].startswith("project-manager daily cap hit: %d recovery faults not run (%s"
                                                      % (len(waiting), left[0])), flags[0]["reason"])
        self.w.flags.remove(flags[0])  # the owner cleared it: still no second one today
        self.run_for(PROJECT_EVERY)
        self.assertEqual([f for f in self.w.flags if f["job_id"] == self.plan and f["kind"] == "helpmee"], [])
        self.run_for(1, start=self.w.now + 24 * H)  # the next UTC day: the queued faults run
        self.run_for(40 * len(waiting))
        self.assertGreaterEqual(len(self.managers()), 8)
        self.assertFalse([k for k in keys if k in self.L.manager_q])

    def test_a_first_try_past_both_allowances_goes_the_usual_way(self):
        self.capped()
        for i in range(pm.RECOVERY_RUNS_PER_DAY):
            self.queue("manager:stalled:j%d:2026-12-15T00:00:00Z" % i)
        self.run_for(40 * pm.RECOVERY_RUNS_PER_DAY)
        self.assertEqual(len(self.managers()), pm.RECOVERY_RUNS_PER_DAY)
        key = "manager:helpmee:f1"
        self.queue(key, first=True)
        self.run_for(60)
        self.assertEqual(len(self.managers()), pm.RECOVERY_RUNS_PER_DAY)
        self.assertNotIn(key, self.L.manager_q)  # held no longer: Steven or the owner take it
        self.assertEqual(self.L.tries.get(key), 0)

    def test_a_capped_review_fault_is_dropped_as_before(self):
        self.capped()
        key = "manager:review:%s:%s" % (self.pid, utc(self.w.now)[:10])
        self.queue(key)
        self.run_for(60)
        self.assertEqual(self.managers(), [])
        self.assertNotIn(key, self.L.manager_q)
        self.assertEqual(self.L.tries.get(key), 0)
        self.assertEqual([f for f in self.w.flags if f["kind"] == "helpmee"], [])

    def test_auto_projects_get_12_runs_a_day_and_plan_6(self):
        self.w.projects[self.pid]["drive"] = "auto"
        self.run_for(1)
        self.L.manager_runs[self.pid] = [utc(self.w.now)[:10], 6]
        self.fail_section()
        self.run_for(2 * PROJECT_EVERY + 5)
        self.assertEqual(len(self.managers()), 1)
        self.assertEqual(self.L.project_plans[self.pid][0]["id"], self.plan)
        self.assertEqual(self.L.project_plans[self.pid][1], "auto")

    def test_one_run_per_project_at_a_time(self):
        self.fail_section("a")
        self.w.projects[self.pid]["sections"][1]["depends_on"] = []
        self.fail_section("b")
        self.run_for(1)
        self.assertEqual(len(self.managers()), 1)
        self.assertEqual(len([k for k in self.L.manager_q if k.startswith("manager:failed:")]), 2)
        self.run_for(PROJECT_EVERY)  # the first run ended (5 ticks): the second fault runs now
        self.assertEqual(len(self.managers()), 2)
        self.assertEqual(self.L.manager_runs[self.pid], [utc(self.w.now)[:10], 2])

    def test_a_capped_project_launches_none(self):
        self.L._projects_capped = lambda now: True
        self.fail_section()
        self.run_for(2 * PROJECT_EVERY + 5)
        self.assertEqual(self.managers(), [])
        self.assertEqual(len(self.L.manager_q), 1)

    def test_no_start_while_the_project_poll_backs_off_on_the_d1_quota(self):
        from tests.test_d1_quota_backoff import boom, quota
        self.fail_section()
        self.L._projects_capped = lambda now: True
        self.run_for(1)
        self.assertEqual(len(self.L.manager_q), 1)
        self.hub.list_projects = boom(quota(3600))
        self.run_for(PROJECT_EVERY + 5)  # the next project poll hits the quota and backs off an hour
        del self.L._projects_capped
        self.run_for(600)
        self.assertEqual(self.managers(), [])

    def test_a_run_the_usage_limit_stopped_runs_again(self):
        self.launcher.handles[:1] = [FakeHandle(ticks=10 ** 6, rc=0, pid=99)]
        self.fail_section()
        self.run_for(1)
        key = next(iter(self.L.manager_q))
        self.assertTrue(self.L._aux_running(self.plan, "manager"))
        self.L._manager_start(self.w.now + 1)
        self.assertIn(key, self.L.manager_q)  # kept while it runs
        self.L.tries[key] = 0  # the stop gives the try back (stages.py)
        self.L.aux.clear()
        self.L._manager_start(self.w.now + 2)
        self.assertEqual(len(self.managers()), 2)

    def test_the_queue_and_day_count_are_saved(self):
        self.fail_section()
        self.L._projects_capped = lambda now: True
        self.L.on_poll([], self.w.now)
        self.L._save(self.w.now + 100)
        L2 = self.make()
        L2._adopt(self.w.now + 100)
        self.assertEqual(set(L2.manager_q), set(self.L.manager_q))


if __name__ == "__main__":
    unittest.main()
