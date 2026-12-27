"""Step 8: the watchdog (one shot, no model) marks stuck jobs stalled; Devops then restarts the Builder."""
import io
import os
import unittest
from unittest import mock

from opsctl import qa, state
from tests.agentsim import ScriptLauncher
from tests.fakes import FakeHandle, tmpdir
from tests.test_listener import SIDS, Case

try:
    from opsctl import watchdog
except ImportError:  # red: the module does not exist yet
    watchdog = None


class WCase(Case):
    def setUp(self):
        super().setUp()
        self.assertIsNotNone(watchdog, "opsctl.watchdog is missing")
        self.mtimes = {}

    def wd(self, at=None):
        out = io.StringIO()
        n = watchdog.run(self.hub, self.sd, self.w.now if at is None else at, out=out,
                         mtime=lambda p: self.mtimes.get(p, self.w.now), pid_alive=lambda pid, sid: True)
        return n, out.getvalue()

    def stalled(self, jid):
        return self.w.active_flag(jid, "stalled")


class HeldTest(WCase):
    def test_AC_8_1_dead_slot_5_min(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=701))
        self.run_for(120)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertEqual(self.wd()[0], 0)  # dead for under 5 minutes
        self.run_for(300)
        n, out = self.wd()
        self.assertEqual(n, 1)
        f = self.stalled(jid)
        self.assertIn("dead", f["reason"])
        self.assertIn(jid, out)

    def test_AC_8_1_dead_in_review_is_stalled(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=20, rc=0, pid=707))
        self.run_for(10)
        self.hub.report(jid, "PR open", state="review", pr_url="https://github.com/me/app/pull/3")
        self.run_for(420)
        self.assertEqual(self.wd()[0], 1)
        self.assertIn("dead", self.stalled(jid)["reason"])

    def test_AC_8_1_idle_log_30_min(self):
        jid = self.approved()
        h = FakeHandle(ticks=10 ** 6, pid=702)
        h.out_path = os.path.join(self.tmp.name, "agent.json")
        self.launcher.add(h)
        self.run_for(10)
        self.mtimes[h.out_path] = self.w.now
        self.run_for(1700)
        self.assertEqual(self.wd()[0], 0)
        self.run_for(200)
        self.assertEqual(self.wd()[0], 1)
        self.assertIn("idle", self.stalled(jid)["reason"])

    def test_AC_8_1_live_agent_left_alone(self):
        jid = self.approved()
        h = FakeHandle(ticks=10 ** 6, pid=703)
        h.out_path = os.path.join(self.tmp.name, "agent.json")
        self.launcher.add(h)
        self.run_for(3600)
        self.mtimes[h.out_path] = self.w.now - 60
        self.assertEqual(self.wd()[0], 0)
        self.assertIsNone(self.stalled(jid))

    def test_AC_8_1_devops_already_on_it(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=704), FakeHandle(ticks=10 ** 6, pid=705))
        self.run_for(60)
        self.hub.set_flag(jid, "devops", "builder asked for help")
        self.run_for(600)
        self.assertEqual(self.wd()[0], 0)


class OwnerWaitTest(WCase):
    def test_AC_8_2_owner_waits_are_never_stalled(self):
        a = self.qualifying()
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=706))
        self.run_for(10)
        self.hub.ask(a, "Which page?")  # needs_answers
        b = self.w.create_job("personal", "me/b", "B", "b")
        self.w.jobs[b].update(state="awaiting_approval", last_activity_at=self.w.now)
        c = self.approved(repo="me/c")
        self.w.jobs[c].update(state="building", holder="d1", lease_expires_at=self.w.now + 10 ** 6)
        self.L.slots[c] = {"job_id": c, "role": "builder", "state": "waiting", "dead_at": None, "session_id": SIDS[9]}
        self.hub.ask(c, "Pay for it?", audience="owner")
        self.w.now += 3 * 3600
        for j in (a, b, c):
            self.w.jobs[j]["last_activity_at"] = self.w.now - 3 * 3600
        self.L._save(self.w.now)
        self.assertEqual(self.wd()[0], 0)

    def test_cancelled_job_is_left_alone_like_failed(self):
        slot = {"role": "builder", "state": "dead", "dead_at": self.w.now - 3600}
        for st, stuck in (("building", True), ("failed", False), ("cancelled", False)):
            why = watchdog.verdict({"id": "j", "state": st}, slot, {}, self.w.now, lambda p: self.w.now)
            self.assertEqual(why is not None, stuck, st)


class LoginHoldTest(WCase):
    """Job 54e8e0a2 step 4: the lane waits for a Claude sign-in."""

    def idle_builder(self, **listener):
        jid = self.approved()
        self.w.jobs[jid].update(state="building", holder="d1", lease_expires_at=self.w.now + 10 ** 6)
        slot = dict({"job_id": jid, "role": "builder", "state": "running", "pid": 1, "session_id": SIDS[9],
                     "log": "/log"}, **listener.pop("slot", {}))
        self.mtimes["/log"] = self.w.now - 4000
        state.update(self.sd, listener=dict({"slots": {jid: slot}, "saved_at": self.w.now}, **listener))
        return jid

    def test_S4_a_fresh_hold_flags_nothing_and_says_so(self):
        self.idle_builder(login_hold={"at": self.w.now})
        n, out = self.wd()
        self.assertEqual(n, 0)
        self.assertIn("waits for a Claude sign-in", out)

    def test_S4_a_hold_of_a_stopped_listener_flags_as_before(self):
        jid = self.idle_builder(login_hold={"at": self.w.now}, saved_at=self.w.now - 600)
        self.assertEqual(self.wd()[0], 1)
        self.assertIsNotNone(self.stalled(jid))

    def test_S4_a_login_slot_is_never_stalled(self):
        jid = self.idle_builder(slot={"state": "login"})
        self.w._set_flag(jid, "question", "q", "agent:d1")
        self.w.now += 4000
        self.assertEqual(self.wd()[0], 0)

    def test_S4_the_leftover_sign_in_helpmee_hides_no_stalled_job(self):
        jid = self.idle_builder()
        self.w._set_flag(jid, "helpmee", "sign in", "agent:d1")
        self.assertEqual(self.wd()[0], 0)
        li = state.load(self.sd)["listener"]
        fid = self.w.active_flag(jid, "helpmee")["id"]
        state.update(self.sd, listener=dict(li, login_flag={"id": fid, "job": jid, "state": "building"}))
        self.assertEqual(self.wd()[0], 1)


class ImagegenHelpmeeTest(WCase):
    def test_AC_2_6_signin_helpmee_waits_and_resumes_on_the_answer(self):
        from opsctl import imagegen
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=100, pid=709))
        self.run_for(30)
        self.hub.ask(jid, imagegen.helpmee("work"), audience="owner")
        self.run_for(1200)
        self.assertEqual(self.L.slots[jid]["state"], "waiting")
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertEqual(self.wd()[0], 0)
        self.assertIsNone(self.stalled(jid))
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=710))
        self.w.person_answer(self.w.questions[-1]["id"], "done")
        self.run_for(120)
        self.assertEqual(len(self.launcher.launched), 2)
        self.assertEqual(self.L.slots[jid]["state"], "running")


class UnheldTest(WCase):
    def test_AC_8_3_approved_nobody_took(self):
        jid = self.approved()
        self.w.jobs[jid]["last_activity_at"] = self.w.now - 1900
        n, _ = self.wd()
        self.assertEqual(n, 1)
        self.assertIn("nobody", self.stalled(jid)["reason"])
        self.assertEqual(self.wd()[0], 0)  # already stalled: not flagged again

    def build_full(self, full, age=0):
        jid = self.approved()
        self.w.jobs[jid]["last_activity_at"] = self.w.now - 1900
        state.update(self.sd, listener=dict(state.load(self.sd).get("listener") or {},
                                            build_full=full, saved_at=self.w.now - age))
        return jid

    def test_build_full_fresh_not_flagged(self):
        self.build_full(True)
        self.assertEqual(self.wd()[0], 0)

    def test_build_full_does_not_hide_unheld_qualifying(self):
        jid = self.build_full(True)
        self.w.jobs[jid]["state"] = "qualifying"
        self.assertEqual(self.wd()[0], 1)

    def test_build_slot_free_flagged(self):
        self.build_full(False)
        self.assertEqual(self.wd()[0], 1)

    def test_build_full_stale_state_flagged(self):
        self.build_full(True, age=600)
        self.assertEqual(self.wd()[0], 1)

    def test_stale_near_flagged(self):
        jid = self.approved()
        self.w.jobs[jid]["last_activity_at"] = self.w.now - 3600
        state.update(self.sd, listener=dict(state.load(self.sd).get("listener") or {},
                                            near=True, saved_at=self.w.now - 600))
        self.assertEqual(self.wd()[0], 1)
        self.assertIsNotNone(self.stalled(jid))

    def test_fresh_near_not_flagged(self):
        jid = self.approved()
        self.w.jobs[jid]["last_activity_at"] = self.w.now - 3600
        state.update(self.sd, listener=dict(state.load(self.sd).get("listener") or {},
                                            near=True, saved_at=self.w.now))
        self.assertEqual(self.wd()[0], 0)

    def test_save_records_build_full(self):
        L = self.make(max_builds=1)
        self.approved()
        L._save(self.w.now)
        self.assertFalse(state.load(self.sd)["listener"]["build_full"])
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=801))
        self.run_for(5, L=L)
        L._save(self.w.now + 100)
        self.assertTrue(state.load(self.sd)["listener"]["build_full"])

    def test_save_records_build_full_when_held_slots_fill(self):
        L = self.make(max_builds=1)
        L.slots["held"] = {"role": "builder", "state": "queued"}
        L._save(self.w.now)
        self.assertTrue(state.load(self.sd)["listener"]["build_full"])

    def test_1edd4916_save_records_build_blocked(self):
        L = self.make(max_builds=1)
        jid = self.approved(repo="me/a")
        self.run_for(1, L=L)
        self.assertEqual(state.load(self.sd)["listener"].get("build_blocked"), [])
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=803))
        self.run_for(5, L=L)
        held = self.approved(repo="me/b")
        self.run_for(60, L=L)
        self.assertEqual(self.w.jobs[held]["state"], "approved")
        self.assertEqual(state.load(self.sd)["listener"].get("build_blocked"), [held])
        self.assertEqual(self.w.jobs[jid]["state"], "building")

    def hold(self, age=0, **kw):
        jid = self.approved()
        self.w.jobs[jid]["last_activity_at"] = self.w.now - 1900
        state.update(self.sd, listener=dict(state.load(self.sd).get("listener") or {},
                                            saved_at=self.w.now - age, **kw))
        return jid

    def test_busy_repo_fresh_not_flagged(self):
        self.hold(busy_repos=["me/app"])
        self.assertEqual(self.wd()[0], 0)

    def test_busy_related_repo_not_flagged(self):
        jid = self.hold(busy_repos=["me/lib"])
        self.w.jobs[jid]["related_repos"] = ["me/lib"]
        self.assertEqual(self.wd()[0], 0)

    def test_busy_repo_given_as_url_not_flagged(self):
        jid = self.hold(busy_repos=["me/app"])
        self.w.jobs[jid]["repo"] = "https://github.com/Me/App"
        self.assertEqual(self.wd()[0], 0)

    def test_other_repo_busy_flagged(self):
        self.hold(busy_repos=["me/other"])
        self.assertEqual(self.wd()[0], 1)

    def test_busy_repo_stale_state_flagged(self):
        self.hold(age=600, busy_repos=["me/app"])
        self.assertEqual(self.wd()[0], 1)

    def test_update_hold_fresh_not_flagged(self):
        self.hold(update_hold=True)
        self.assertEqual(self.wd()[0], 0)

    def test_update_hold_stale_flagged(self):
        self.hold(age=600, update_hold=True)
        self.assertEqual(self.wd()[0], 1)

    def test_1edd4916_build_blocked_fresh_not_flagged(self):
        jid = self.approved()
        self.w.jobs[jid]["last_activity_at"] = self.w.now - 1900
        state.update(self.sd, listener={"build_blocked": [jid], "saved_at": self.w.now})
        self.assertEqual(self.wd()[0], 0)

    def test_build_blocked_stale_state_flagged(self):
        jid = self.approved()
        self.w.jobs[jid]["last_activity_at"] = self.w.now - 1900
        state.update(self.sd, listener={"build_blocked": [jid], "saved_at": self.w.now - 600})
        self.assertEqual(self.wd()[0], 1)

    def test_build_blocked_other_job_flagged(self):
        self.hold(build_blocked=["other"])
        self.assertEqual(self.wd()[0], 1)

    def test_update_hold_does_not_hide_unheld_qualifying(self):
        jid = self.hold(update_hold=True)
        self.w.jobs[jid]["state"] = "qualifying"
        self.assertEqual(self.wd()[0], 1)

    def test_save_records_busy_repos_and_update_hold(self):
        L = self.make(max_builds=4, max_builds_per_repo=1)
        self.approved()
        L._save(self.w.now)
        d = state.load(self.sd)["listener"]
        self.assertEqual((d["busy_repos"], d["update_hold"]), ([], False))
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=802))
        self.run_for(5, L=L)
        L.update_hold = True
        L._save(self.w.now + 100)
        d = state.load(self.sd)["listener"]
        self.assertEqual((d["busy_repos"], d["update_hold"]), (["me/app"], True))


    def capped(self, age=0, **kw):
        jid = self.approved(**kw)
        self.w.jobs[jid]["last_activity_at"] = self.w.now - 1900
        state.update(self.sd, listener=dict(state.load(self.sd).get("listener") or {},
                                            project_capped=True, saved_at=self.w.now - age))
        return jid

    def test_project_capped_project_job_not_flagged(self):
        self.capped(project_id="p1", project_role="section")
        self.assertEqual(self.wd()[0], 0)

    def test_project_capped_section_key_job_not_flagged(self):
        jid = self.capped()
        self.w.jobs[jid]["section_key"] = "voice-router"
        self.assertEqual(self.wd()[0], 0)

    def test_project_capped_plain_job_flagged(self):
        self.capped()
        self.assertEqual(self.wd()[0], 1)

    def test_project_capped_stale_state_flagged(self):
        self.capped(age=600, project_id="p1", project_role="section")
        self.assertEqual(self.wd()[0], 1)

    def test_project_not_capped_project_job_flagged(self):
        jid = self.capped(project_id="p1", project_role="section")
        state.update(self.sd, listener=dict(state.load(self.sd)["listener"], project_capped=False))
        self.assertEqual(self.wd()[0], 1)

    def waits(self, L, running, **job):
        """Builders run for the running jobs; one more approved job (job kw) then waits 31 min; the listener saves."""
        for i, kw in enumerate(running):
            self.launcher.add(FakeHandle(ticks=10 ** 6, pid=900 + i))
            self.approved(**kw)
        self.run_for(120, L=L)
        jid = self.approved(**job)
        self.run_for(120, L=L)
        self.assertEqual(self.w.jobs[jid]["state"], "approved")
        self.w.now += 1900
        self.w.jobs[jid]["last_activity_at"] = self.w.now - 1900
        L._save(self.w.now)
        return self.wd()[0]

    def test_1edd4916_repo_cap_not_flagged(self):
        self.assertEqual(self.waits(self.make(max_builds=4, max_builds_per_repo=1), [{}]), 0)

    def test_1edd4916_branch_in_use_not_flagged(self):
        self.assertEqual(self.waits(self.make(max_builds=4), [{"branch": "ops/shared"}], branch="ops/shared"), 0)

    def test_1edd4916_two_live_builders_not_flagged(self):
        L = self.make(max_builds=2)
        self.assertEqual(self.waits(L, [{"repo": "me/a"}, {"repo": "me/b"}], repo="me/c"), 0)
        self.assertEqual(len(L._of("builder", "running")), 2)

    def sibling_full(self):
        """One own and one sibling Builder fill max_builds=2; a second job then waits, approved, 31 min."""
        d = os.path.join(self.tmp.name, "sibling")
        state.save(d, {"listener": {"slots": {"s": {"role": "builder", "state": "running", "pid": 950,
                                                     "session_id": "s950"}}}})
        self.alive[950] = True
        L = self.make(max_builds=2, siblings=[d])
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=900))
        self.approved(repo="me/a")
        self.run_for(120, L=L)
        self.assertEqual(len(L._of("builder", "running")), 1)
        jid = self.approved(repo="me/b")
        self.w.jobs[jid]["last_activity_at"] = self.w.now - 1900
        L._save(self.w.now)
        return L, jid

    def test_60e6bafd_sibling_full_not_flagged(self):
        L, jid = self.sibling_full()
        self.assertEqual(self.wd()[0], 0)
        self.assertIsNone(self.stalled(jid))
        self.alive[950] = False
        L._save(self.w.now)
        self.assertEqual(self.wd()[0], 1)
        self.assertIsNotNone(self.stalled(jid))

    def test_60e6bafd_sibling_full_stale_flagged(self):
        _, jid = self.sibling_full()
        self.assertEqual(self.wd(at=self.w.now + 600)[0], 1)
        self.assertIsNotNone(self.stalled(jid))

    def test_AC_8_3_fresh_approved_left_alone(self):
        jid = self.approved()
        self.w.jobs[jid]["last_activity_at"] = self.w.now - 60
        self.assertEqual(self.wd()[0], 0)

    def test_AC_8_3_question_with_no_steven(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=707))
        self.run_for(10)
        self.hub.ask(jid, "stdlib?")
        self.run_for(10)
        self.L.aux.clear()  # no Steven running (e.g. the launch keeps failing)
        self.L._save(self.w.now)
        self.w.now += 1900
        n, _ = self.wd()
        self.assertEqual(n, 1)
        self.assertIn("question", self.stalled(jid)["reason"])


QA_LOST = 20 * 60


class QaLostTest(WCase):
    PR = "https://github.com/me/app/pull/21"
    HEAD = "c" * 40

    def test_qa_lost_secs_is_20_min(self):
        self.assertEqual(getattr(watchdog, "QA_LOST_SECS", None), QA_LOST)

    def requested(self):
        """A review job whose Builder died (rc 1) after its QA Kevin request; this personal lane never starts Kevin."""
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=20, rc=1, pid=710))
        self.run_for(10)
        self.hub.report(jid, "PR open", state="review", pr_url=self.PR)
        self.run_for(30)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.hub.progress(jid, qa.request_entry(self.PR, self.HEAD))
        self.run_for(60)
        return jid

    def test_lost_qa_request_sets_devops_after_qa_lost_secs(self):
        jid = self.requested()
        why = "QA Kevin request for %s@%s pending" % (self.PR, self.HEAD[:12])
        self.assertEqual(self.wd(at=self.w.now + 600)[0], 0)  # younger than QA_LOST_SECS: the listener may still start him
        self.assertIsNone(self.stalled(jid))
        n, out = self.wd(at=self.w.now + QA_LOST)
        self.assertEqual(n, 1, out)
        f = self.w.active_flag(jid, "devops")
        self.assertIn(why, f["reason"])
        self.assertIn("with no QA run and no live Builder", f["reason"])
        self.assertIsNone(self.stalled(jid))

    def job(self, at):
        return {"id": "j1", "state": "review", "flags": [], "questions": [],
                "progress": [{"at": at, "text": qa.request_entry(self.PR, self.HEAD)}]}

    def test_verdict_names_the_lost_request(self):
        now = 10 ** 9
        slot = {"role": "builder", "state": "dead", "dead_at": now - 3600}
        why = watchdog.verdict(self.job(now - QA_LOST - 60), slot, {}, now, lambda p: now)
        self.assertEqual(why, "QA Kevin request for %s@%s pending 21 min with no QA run and no live Builder"
                         % (self.PR, self.HEAD[:12]))

    def test_kevin_running_or_a_young_request_is_left_alone(self):
        now = 10 ** 9
        slot = {"role": "builder", "state": "dead", "dead_at": now - 3600}
        old = self.job(now - 2 * QA_LOST)
        self.assertIsNone(watchdog.verdict(old, slot, {"j1:qa-kevin": {"job_id": "j1", "role": "qa-kevin"}}, now, None))
        self.assertIsNone(watchdog.verdict(self.job(now - 60), slot, {}, now, None))
        self.assertIsNone(watchdog.verdict(self.job(now - 60), None, {}, now, None))

    def test_no_slot_here_waits_for_the_holders_kevin_tries_then_flags(self):
        from opsctl.listen.common import AUX_MAX, AUX_TRIES
        now = 10 ** 9
        self.assertIsNone(watchdog.verdict(self.job(now - QA_LOST - 60), None, {}, now, None))
        why = watchdog.verdict(self.job(now - QA_LOST - AUX_TRIES * AUX_MAX - 60), None, {}, now, None)
        self.assertTrue(why.startswith("QA Kevin request for %s@%s pending" % (self.PR, self.HEAD[:12])), why)

    def test_a_verdict_after_the_request_is_not_lost(self):
        now = 10 ** 9
        j = self.job(now - 2 * QA_LOST)
        j["progress"].append({"at": now - 60, "text": qa.verdict_entry("FAIL", self.PR, self.HEAD)})
        why = watchdog.verdict(j, {"role": "builder", "state": "dead", "dead_at": now - 3600}, {}, now, None)
        self.assertNotIn("QA Kevin", why or "")


class KillTest(WCase):
    def test_AC_8_4_killed_builder_is_resumed_and_finishes(self):
        pr = "https://github.com/me/app/pull/12"

        def builder_works(a):
            a.job("progress", "--text", "step 1 of 2 done", "--step", "1", "--of", "2")

        def devops_restarts(a):
            assert "stalled" in a.cmd.stdin
            a.job("restart", "--note", "builder was killed; resume it")
            a.job("flag", "clear", "--kind", "stalled")

        def builder_finishes(a):
            assert "builder was killed" in a.cmd.stdin
            a.job("progress", "--text", "step 2 of 2 done", "--step", "2", "--of", "2")
            a.job("review", "--pr", pr)
            a.job("done", "--pr", pr)

        jid = self.approved()
        sl = ScriptLauncher(self.hub, [("ops-builder", builder_works, 10 ** 6), ("devops", devops_restarts, 3),
                                       ("ops-builder", builder_finishes, 3)])
        L = self.make(launcher=sl)
        self.run_for(30, L=L)
        L.handles[jid].killed = True  # kill the Builder mid-job
        for _ in range(6):  # the watchdog timer: every 30 minutes, here every 5
            self.run_for(300, L=L)
            self.wd()
        self.assertEqual(self.w.jobs[jid]["state"], "done")
        self.assertEqual(sl.scripts, [])
        resumed = sl.launched[2][0].argv
        self.assertEqual(resumed[resumed.index("--resume") + 1], SIDS[0])
        self.assertIsNone(self.stalled(jid))


class CliTest(WCase):
    def test_AC_8_1_watchdog_with_no_listener_state(self):
        self.assertEqual(self.wd()[0], 0)


class UsagePauseTest(unittest.TestCase):
    """Job 202e8ebc step 6: a run paused for the Claude usage limit is never stalled."""
    NOW = 1795640000

    def job(self, *flags):
        return {"id": "j1", "state": "building", "flow": "v3", "questions": [],
                "flags": [{"kind": k, "set_at": self.NOW - 3600, "cleared_at": None} for k in flags]}

    def verdict(self, job, slot):
        return watchdog.verdict(job, slot, {}, self.NOW, lambda p: self.NOW)

    def test_S6_usage_slot_paused_3h_is_not_stalled(self):
        slot = {"state": "usage", "role": "builder", "resume_at": self.NOW + 60, "dead_at": None}
        self.assertIsNone(self.verdict(self.job(), dict(slot, paused_at=self.NOW - 3 * 3600)))
        self.assertIsNone(self.verdict(self.job("question"), slot))

    def test_a_builder_waiting_for_build_room_to_auto_resume_is_not_stalled(self):
        slot = {"state": "resume", "role": "builder", "dead_at": None, "why": "exited rc 0 with the job still review"}
        self.assertIsNone(self.verdict(dict(self.job(), state="review"), slot))

    def test_S6_active_usage_flag_with_an_open_steven_question_is_not_stalled(self):
        self.assertIsNone(self.verdict(self.job("usage", "question"), None))

    def test_S6_dead_slot_without_the_flag_still_stalls(self):
        slot = {"state": "dead", "role": "builder", "dead_at": self.NOW - 600, "why": "exited (rc 1)"}
        self.assertIn("dead for 10 min", self.verdict(self.job(), slot))


class ResumeQueuedTest(WCase):
    NOW = 10 ** 9
    PR = "https://github.com/me/app/pull/21"

    def run_watchdog(self, slot="dead", qa_pending=True, saved_age=0, listed=("j1",), idle=0):
        job = {"id": "j1", "flow": "v3", "state": "review", "flags": [], "questions": [], "progress":
               [{"at": self.NOW - 34 * 60, "text": qa.request_entry(self.PR, "c" * 40)}] if qa_pending else []}
        state.update(self.sd, listener={"saved_at": self.NOW - saved_age, "resume_blocked": list(listed),
                                        "slots": {"j1": {"role": "builder", "state": slot, "log": "l",
                                                         "dead_at": self.NOW - 3600}}})
        kinds = []

        class Hub:
            def set_flag(self, jid, kind, reason):
                kinds.append(kind)

        with mock.patch.object(watchdog.progress, "list_jobs", return_value=([job], None)):
            watchdog.run(Hub(), self.sd, self.NOW, out=io.StringIO(), mtime=lambda p: self.NOW - idle,
                         pid_alive=lambda pid, sid: True)
        return kinds

    def test_queued_resume_with_a_pending_qa_request_is_not_flagged(self):
        self.assertEqual(self.run_watchdog(), [])

    def test_queued_resume_of_a_dead_builder_is_not_flagged(self):
        self.assertEqual(self.run_watchdog(qa_pending=False), [])

    def test_stale_state_or_unlisted_job_is_flagged(self):
        self.assertEqual(self.run_watchdog(saved_age=600), ["devops"])
        self.assertEqual(self.run_watchdog(listed=("other",)), ["devops"])
        self.assertEqual(self.run_watchdog(qa_pending=False, listed=()), ["stalled"])

    def test_listed_running_slot_with_an_idle_log_is_stalled(self):
        self.assertEqual(self.run_watchdog(slot="running", qa_pending=False, idle=3600), ["stalled"])


if __name__ == "__main__":
    unittest.main()


class ReviewFixTest(WCase):
    """Review fixes for step 8."""

    def test_AC_8_3_usage_pause_is_not_a_stall(self):
        jid = self.approved()
        self.usage.near = True
        self.run_for(60)
        self.w.jobs[jid]["last_activity_at"] = self.w.now - 3600
        self.assertEqual(self.wd()[0], 0)

    def test_AC_8_3_other_lane_is_not_ours(self):
        self.run_for(5)  # the listener saved its lane
        jid = self.w.create_job("work", "corp/x", "W", "w")
        self.w.jobs[jid].update(state="approved", last_activity_at=self.w.now - 3600)
        self.hub.lane = "work"  # a hub that leaks another lane's job must not get a flag from us
        self.hub.lane = "personal"
        self.assertEqual(self.wd()[0], 0)
        jobs = [dict(self.w.view(self.w.jobs[jid]))]
        n = watchdog.run(type("H", (), {"jobs": lambda s, **k: jobs, "set_flag": lambda s, *a: None})(), self.sd,
                         self.w.now, out=__import__("io").StringIO())
        self.assertEqual(n, 0)

    def test_AC_8_3_iso_offset_times(self):
        jid = self.approved()
        self.w.jobs[jid]["last_activity_at"] = __import__("time").strftime(
            "%Y-%m-%dT%H:%M:%S+00:00", __import__("time").gmtime(self.w.now - 1900))
        self.assertEqual(self.wd()[0], 1)


class ProgressCursorTest(WCase):
    """v3.33: the watchdog lists open jobs only, with its stored progress cursor (state.json key `watchdog`)."""

    def setUp(self):
        super().setUp()
        self.job = self.approved()
        self.w.jobs[self.job]["last_activity_at"] = self.w.now - 1900
        self.done = self.approved(repo="me/done")
        self.w.jobs[self.done].update(state="done", last_activity_at=self.w.now - 1900)
        for jid, t in ((self.job, "one"), (self.done, "d"), (self.job, "two")):
            self.w.progress.append({"id": self.w._id("p"), "job_id": jid, "at": self.w.now - 1900, "actor": "x",
                                    "text": t})

    def lists(self):
        return [c for c in self.hub.calls if c[0] == "jobs"]

    def stored(self):
        from opsctl import state
        return (state.load(self.sd).get("watchdog") or {}).get("progress") or {}

    def test_step5_open_jobs_with_the_cursor_and_flags_only_the_open_job(self):
        self.assertEqual(self.wd()[0], 1)
        self.assertTrue(self.stalled(self.job))
        self.assertFalse(self.stalled(self.done))
        self.assertEqual(self.lists(), [("jobs", None, None, True, 0)])
        self.assertEqual(self.stored(), {self.job: {"cursor": 3, "last_progress_at": self.w.now - 1900}})
        self.w.progress.append({"id": "p-new", "job_id": self.job, "at": self.w.now, "actor": "x", "text": "three"})
        self.wd()
        self.assertEqual(self.lists()[-1], ("jobs", None, None, True, 3))
        self.assertEqual(self.stored()[self.job], {"cursor": 4, "last_progress_at": self.w.now})
        self.assertEqual([c for c in self.hub.calls if c[0] == "job"], [])

    def test_step5_a_job_with_no_cursor_is_read_in_full_once_and_closed_jobs_are_pruned(self):
        self.wd()
        other = self.w.create_job("personal", "me/x", "X", "p")
        self.wd()
        self.wd()
        self.assertEqual([c for c in self.hub.calls if c[0] == "job"], [("job", other, 0)])
        self.w.jobs[other]["state"] = "done"
        self.wd()
        self.assertEqual(set(self.stored()), {self.job})

    def test_step5_an_old_hub_still_gets_the_job_flagged(self):
        from opsctl.hub import HubError
        real = self.hub.jobs
        calls = []

        def old(flag=None, state=None, open_only=False, progress_since=None):
            calls.append((open_only, progress_since))
            if open_only or progress_since is not None:
                raise HubError("422", 422, {})
            return real(flag, state)
        self.hub.jobs = old
        self.assertEqual(self.wd()[0], 1)
        self.assertEqual(calls, [(True, 0), (True, None), (False, None)])

    def test_review_a_failing_full_read_or_a_corrupt_watchdog_key_still_flags(self):
        from opsctl import state
        from opsctl.hub import HubError

        def boom(*a, **k):
            raise HubError("500", 500, {})
        state.update(self.sd, watchdog={"progress": {self.job: {"cursor": "x"}}})
        self.wd()  # the corrupt cursor costs one full read (a list from 0)
        self.hub.job = boom
        self.w.create_job("personal", "me/x", "New", "p")  # no cursor: its full read fails
        self.w.flags.clear()
        self.assertEqual(self.wd()[0], 1)
        for bad in ("junk", {"progress": ["x"]}):
            state.update(self.sd, watchdog=bad)
            self.w.flags.clear()
            self.assertEqual(self.wd()[0], 1)


class TmpPassTest(unittest.TestCase):
    """Every pass also runs the sweep's tmp kind against the open jobs it listed; it never posts a sweep report."""
    L = "aaaaaaaa-1111-4111-8111-111111111111"

    def setUp(self):
        from opsctl.hub import HubError
        self.HubError = HubError
        t = tmpdir()
        self.addCleanup(t.cleanup)
        self.now = 10 ** 9
        self.sd, self.tmp = os.path.join(t.name, "state"), os.path.join(t.name, "tmp")
        old = self.now - 3 * 3600
        self.forge, self.live = os.path.join(self.tmp, "uiforge-old"), os.path.join(self.sd, "tmp", self.L)
        for p in (self.forge, self.live):
            os.makedirs(p)
            os.utime(p, (old, old))
        self.posts, self.down = [], False

    def jobs(self, **_):
        if self.down:
            raise self.HubError("hub unreachable")
        return [{"id": self.L, "state": "building"}]

    def wd(self):
        hub = type("H", (), {"jobs": lambda s, **k: self.jobs(**k), "set_flag": lambda s, *a: None,
                             "post_sweep": lambda s, body: self.posts.append(body)})()
        watchdog.run(hub, self.sd, self.now, out=io.StringIO(), env={"TMPDIR": self.tmp, "HOME": self.tmp})

    def test_watchdog_runs_tmp_pass(self):
        self.wd()
        self.assertFalse(os.path.exists(self.forge))
        self.assertTrue(os.path.isdir(self.live))
        self.assertEqual(self.posts, [])

    def test_AC_1_5_watchdog_cleans_short_and_full_job_folders(self):
        tmp, done = os.path.join(self.sd, "tmp"), "bbbbbbbb-2222-4222-8222-222222222222"
        old = self.now - 3 * 3600
        for n in (self.L[:8], done, done[:8]):
            os.makedirs(os.path.join(tmp, n))
            os.utime(os.path.join(tmp, n), (old, old))
        self.wd()
        self.assertEqual(sorted(os.listdir(tmp)), sorted([self.L, self.L[:8]]))

    def test_watchdog_hub_down_removes_nothing(self):
        self.down = True
        self.wd()
        self.assertTrue(os.path.isdir(self.forge))
        self.assertTrue(os.path.isdir(self.live))
