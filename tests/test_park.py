"""Job 90eed52a: `opsctl job park --until-job` parks a Builder until another job has ended. Fake launcher, in-memory
hub; no live services."""
import io
import json
import os
import unittest
from unittest import mock

from opsctl import jobcli, status, watchdog
from opsctl.hub import HubError
from tests.fakes import FakeHandle
from tests.test_flag_cleared_resume import ClearedCase

WHY = "the live check needs its result"


class ParkCase(ClearedCase):
    def setUp(self):
        super().setUp()
        self.other = self.draft()

    def draft(self):
        return self.w.create_job("personal", "me/app", "The other job", "Do it")

    def cli(self, role, *argv, job):
        env = {"OPSCTL_STATE_DIR": self.sd, "OPSCTL_ROLE": role, "OPSCTL_JOB_ID": job}
        out = io.StringIO()
        return jobcli.main(list(argv), env=env, hub=self.hub, out=out, gh=lambda a: (1, "no gh")), out.getvalue()

    def park(self, jid, other=None, role="devops"):
        rc, out = self.cli(role, "park", "--until-job", other or self.other, "--reason", WHY, job=jid)
        self.assertEqual(rc, 0, out)
        return out

    def dead(self, rc=1, **kw):
        jid = self.approved(**kw)
        self.launcher.add(FakeHandle(ticks=10, rc=rc, pid=900))
        self.run_for(40)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        return jid

    def parked(self, **kw):
        jid = self.dead(**kw)
        self.park(jid)
        self.run_for(5)
        self.assertEqual(self.state_of(jid), "parked")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=902))
        return jid

    def running(self, ticks, rc=0, **kw):
        jid = self.approved(**kw)
        self.launcher.add(FakeHandle(ticks=ticks, rc=rc, pid=900))
        self.run_for(10)
        self.assertEqual(self.state_of(jid), "running")
        return jid

    def state_of(self, jid):
        return self.L.slots[jid]["state"]

    def requested(self, jid):
        return os.path.exists(os.path.join(self.sd, "requests", "%s.json" % jid))

    def end_other(self, st="done"):
        self.w.jobs[self.other]["state"] = st

    def reads(self):
        return self.hub.calls.count(("job", self.other))

    def builders_of(self, jid):
        return [c for c, e in self.launcher.launched if e["OPSCTL_JOB_ID"] == jid and e["OPSCTL_ROLE"] == "builder"]

    def assert_unparked_once(self, jid, ended="done"):
        self.assertEqual(len(self.builders_of(jid)), 2, self.logs)
        self.assertEqual(self.state_of(jid), "running")
        self.assertIn("job %s" % self.other, self.builders_of(jid)[1].stdin)
        self.assertIn("is %s" % ended, self.builders_of(jid)[1].stdin)
        self.assertEqual(len([t for t in self.progress_texts(jid) if "unparked" in t]), 1, self.progress_texts(jid))


class DevopsParksTest(ParkCase):
    def test_nothing_starts_while_the_other_job_is_open_then_the_builder_resumes_once(self):
        self.L = self.make(hold_dead=1800)
        jid = self.exited()
        self.park(jid)
        self.clear(jid)
        self.run_for(4000)
        self.assertEqual(self.state_of(jid), "parked")
        self.assertEqual(self.w.jobs[jid]["state"], "building")
        self.assertEqual(self.w.jobs[jid]["holder"], "d1")
        self.assertEqual(self.reads(), 1)  # the command's own: the poll list shows the other job
        out = io.StringIO()
        self.assertEqual(watchdog.run(self.hub, self.sd, self.w.now, out=out, mtime=lambda p: 0,
                                      pid_alive=lambda pid, sid: False), 0, out.getvalue())
        self.L = self.make(hold_dead=1800)
        self.run_for(600)
        self.assertEqual(self.state_of(jid), "parked")
        self.assertEqual(len(self.builders()), 1)
        self.end_other()
        self.run_for(1200)
        self.assert_unparked_once(jid)

    def test_the_command_posts_a_line_that_names_the_other_job_and_status_says_why(self):
        jid = self.parked()
        [line] = [t for t in self.progress_texts(jid) if "parked until" in t]
        self.assertIn(self.other, line)
        self.assertIn(WHY, line)
        s = self.L.slots[jid]
        shown = dict(job_id=jid, role="builder", state="parked", cwd=None, repos=[], pid=None, alive=False, why=s["why"])
        self.assertIn(self.other, status.job_lines({"slots": [shown]})[0])

    def test_every_ended_state_and_a_gone_job_unpark(self):
        for st in ("failed", "dead", "cancelled", "gone"):
            with self.subTest(st):
                self.other = self.draft()
                jid = self.parked(repo="me/%s" % st)
                if st == "gone":
                    del self.w.jobs[self.other]
                else:
                    self.end_other(st)
                self.run_for(700)
                self.assert_unparked_once(jid, st)
                self.L.handles[jid].kill()
                self.w.jobs[jid]["state"] = "done"
                self.run_for(100)

    def test_a_failed_read_keeps_it_parked_and_is_repeated_every_ten_minutes_at_most(self):
        jid = self.parked()
        self.end_other()
        real, tried = self.hub.job, []

        def job(i, *a, **kw):
            if i == self.other:
                tried.append(self.w.now)
                raise HubError("500", 500)
            return real(i, *a, **kw)
        self.hub.job = job
        self.run_for(1900)
        self.assertEqual(self.state_of(jid), "parked")
        self.assertIn(len(tried), (3, 4))
        self.hub.job = real
        self.run_for(700)
        self.assert_unparked_once(jid)

    def test_an_open_flag_keeps_it_parked_after_the_other_job_ended(self):
        for kind in ("helpmee", "devops"):
            with self.subTest(kind):
                self.other = self.draft()
                jid = self.parked(repo="me/%s" % kind)
                self.w._set_flag(jid, kind, "stuck", "owner")
                self.end_other()
                self.run_for(100)
                self.assertEqual(self.state_of(jid), "parked")
                self.assertEqual(len(self.builders_of(jid)), 1)
                for h in list(self.L.aux_handles.values()):
                    h.kill()
                self.launcher.handles[:] = [FakeHandle(ticks=10 ** 6, pid=903)]
                self.w.person_clear_flag(jid, kind)
                self.run_for(700)
                self.assert_unparked_once(jid)
                self.L.handles[jid].kill()
                self.w.jobs[jid]["state"] = "done"
                self.run_for(100)

    def test_a_parked_slot_takes_no_build_room_but_keeps_its_branch(self):
        self.L = self.make(max_builds=1, max_builds_per_repo=1)
        jid = self.parked()
        count, branches = self.L._repo_load()
        self.assertEqual(count, {})
        self.assertEqual(branches, {("me/app", "ops/%s" % jid)})
        second = self.approved(path="b")
        self.run_for(60)
        self.assertEqual(self.state_of(second), "running")

    def test_restart_unparks_at_once(self):
        jid = self.parked()
        rc, out = self.cli("devops", "restart", "--note", "go on now", job=jid)
        self.assertEqual(rc, 0, out)
        self.run_for(60)
        self.assertEqual(self.state_of(jid), "running")
        self.assertIn("go on now", self.builders()[1].stdin)
        self.end_other()
        self.run_for(700)
        self.assertEqual(len(self.builders()), 2)

    def test_a_slot_paused_for_the_usage_limit_is_parked_and_loses_its_usage_flag(self):
        jid = self.dead()
        self.L._pause(jid, self.L.slots[jid], self.w.now + 300, self.w.now)
        self.park(jid)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=902))
        self.run_for(900)
        self.assertEqual(self.state_of(jid), "parked")
        self.assertIsNone(self.w.active_flag(jid, "usage"))
        self.end_other()
        self.run_for(700)
        self.assert_unparked_once(jid)

    def test_a_usage_flag_the_hub_did_not_clear_is_cleared_later_and_the_builder_still_resumes(self):
        jid = self.dead()
        self.L._pause(jid, self.L.slots[jid], self.w.now + 300, self.w.now)
        clear, down = self.hub.clear_flag, [HubError("down", status=503), HubError("slow down", status=429)]

        def flaky(*args):
            if down:
                raise down.pop()
            return clear(*args)
        self.hub.clear_flag = flaky
        self.park(jid)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=902))
        self.run_for(300)
        self.assertEqual(self.state_of(jid), "parked")
        self.assertIsNone(self.w.active_flag(jid, "usage"))
        self.end_other()
        self.run_for(700)
        self.assert_unparked_once(jid)

    def test_a_hub_without_a_usage_flag_is_asked_to_clear_it_once(self):
        jid = self.dead()
        self.L._pause(jid, self.L.slots[jid], self.w.now + 300, self.w.now)
        self.hub.clear_flag = mock.Mock(side_effect=HubError("no such flag", status=404))
        self.park(jid)
        self.run_for(300)
        self.assertEqual((self.state_of(jid), self.hub.clear_flag.call_count), ("parked", 1))

    def test_a_slot_that_waits_for_build_room_is_parked(self):
        jid = self.dead()
        self.usage.near = True
        self.L.slots[jid].update(state="resume", auto_resumes=1)
        self.park(jid)
        self.usage.near = False
        self.L.next_beat = self.w.now  # the heartbeat would resume it before the poll reads the request
        self.run_for(300)
        self.assertEqual(self.state_of(jid), "parked")
        self.assertEqual(len(self.builders()), 1)


class BuilderParksTest(ParkCase):
    def test_a_running_builder_is_not_killed_and_not_auto_resumed_after_its_exit(self):
        jid = self.running(ticks=200)
        self.assertIn("end your turn", self.park(jid, role="builder"))
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=902))
        self.run_for(100)
        self.assertEqual(self.state_of(jid), "running")
        self.run_for(900)
        self.assertEqual(self.state_of(jid), "parked")
        self.assertFalse(self.requested(jid))
        self.assertEqual(len(self.builders()), 1)
        self.end_other()
        self.run_for(700)
        self.assert_unparked_once(jid)

    def test_a_local_builder_is_parked_and_resumed_too(self):
        jid = self.running(ticks=60, agent="local-builder")
        self.park(jid, role="builder")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=902))
        self.run_for(300)
        self.assertEqual(self.state_of(jid), "parked")
        self.end_other()
        self.run_for(700)
        self.assert_unparked_once(jid)

    def test_a_builder_that_ended_while_the_listener_was_down_is_parked(self):
        jid = self.running(ticks=10 ** 6)
        self.park(jid, role="builder")
        self.L = self.make()  # pid 900 is not alive
        self.run_for(300)
        self.assertEqual(self.state_of(jid), "parked")
        self.assertEqual(len(self.builders()), 1)

    def test_a_job_that_went_to_review_before_the_exit_is_not_parked(self):
        jid = self.running(ticks=60, rc=1)
        self.park(jid, role="builder")
        self.w.jobs[jid]["state"] = "review"
        self.run_for(200)
        self.assertEqual(self.state_of(jid), "dead")
        self.assertFalse(self.requested(jid))

    def test_a_parked_builder_whose_run_hit_the_usage_limit_is_parked_not_paused(self):
        jid = self.running(ticks=60, rc=1)
        self.park(jid, role="builder")
        self.L._limit_hit = lambda log, now: now + 120
        self.run_for(900)
        self.assertEqual(self.state_of(jid), "parked")
        self.assertEqual(len(self.builders()), 1)

    def test_an_answer_reaches_a_builder_that_asked_and_parked_and_it_parks_after_that_run(self):
        jid = self.running(ticks=60)
        self.hub.ask(jid, "which one?", audience="owner")
        self.park(jid, role="builder")
        self.run_for(200)
        self.assertEqual(self.state_of(jid), "waiting")
        self.launcher.add(FakeHandle(ticks=60, rc=0, pid=902))
        self.w.person_answer(self.w.questions[-1]["id"], "the first")
        self.run_for(400)
        self.assertEqual(self.state_of(jid), "parked")
        self.assertIn("the first", self.builders()[1].stdin)
        self.assertEqual(len(self.builders()), 2)

    def test_a_second_park_changes_the_job_it_waits_for(self):
        jid = self.parked()
        self.other, first = self.draft(), self.other
        self.park(jid)
        self.w.jobs[first]["state"] = "done"
        self.run_for(700)
        self.assertEqual(self.state_of(jid), "parked")
        self.end_other()
        self.run_for(700)
        self.assert_unparked_once(jid)

    def same_tick(self, rc):
        """The request lands after the exit was reaped, in the same tick."""
        jid = self.running(ticks=60, rc=rc)
        self.launcher.add(FakeHandle(ticks=60, rc=rc, pid=902))
        real, done = self.L._ended, []

        def ended(i, s, code, now):
            real(i, s, code, now)
            if not done:
                done.append(1)
                self.park(jid, role="devops")
        self.L._ended = ended
        self.run_for(400)
        self.assertEqual(self.state_of(jid), "parked")
        self.assertFalse(self.requested(jid))
        return jid

    def test_exit_then_request_in_one_tick_parks_a_dead_slot(self):
        self.same_tick(rc=1)
        self.assertEqual(len(self.builders()), 1)

    def test_exit_then_request_in_one_tick_parks_an_auto_resumed_builder_when_that_run_ends(self):
        self.same_tick(rc=0)
        self.assertEqual(len(self.builders()), 2)


class RefusalTest(ParkCase):
    def refused(self, jid, *words, other=None, reason=WHY, role="builder"):
        rc, out = self.cli(role, "park", "--until-job", other or self.other, "--reason", reason, job=jid)
        self.assertNotEqual(rc, 0, out)
        for w in words:
            self.assertIn(w, out)
        self.assertFalse(self.requested(jid) and self.kind_of(jid) == "park")
        self.assertEqual([t for t in self.progress_texts(jid) if "parked until" in t], [])

    def kind_of(self, jid):
        with open(os.path.join(self.sd, "requests", "%s.json" % jid)) as f:
            return json.load(f).get("kind")

    def test_each_refusal(self):
        jid = self.running(ticks=10 ** 6)
        self.refused(jid, "itself", other=jid)
        self.refused(jid, "cannot be read", other="00000000-0000-4000-8000-000000000000")
        self.refused(jid, "cannot be read", other=self.w.create_job("work", "me/app", "Work", "x"))
        self.refused(jid, "--reason", reason=" ")
        for st in ("done", "failed", "dead", "cancelled"):
            self.end_other(st)
            self.refused(jid, "ended", st)
        self.end_other("draft")
        self.w.jobs[jid]["state"] = "review"
        self.refused(jid, "building")
        self.w.jobs[jid]["state"] = "building"
        self.refused(jid, role="steven")

    def test_a_hub_error_on_the_other_job_refuses(self):
        jid = self.running(ticks=10 ** 6)
        real = self.hub.job

        def job(i, *a, **kw):
            if i == self.other:
                raise HubError("wrong lane", 403)
            return real(i, *a, **kw)
        self.hub.job = job
        self.refused(jid, "cannot be read")

    def test_two_jobs_are_not_parked_on_each_other(self):
        first = self.running(ticks=60)
        second = self.approved(repo="me/two")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=902))
        self.run_for(35)
        self.park(first, other=second, role="builder")
        self.refused(second, "parked on", other=first)  # the request is not read yet
        self.run_for(60)
        self.assertEqual(self.state_of(first), "parked")
        self.refused(second, "parked on", other=first)
        third = self.approved(repo="me/three")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=903))
        self.run_for(35)
        self.park(second, other=third, role="builder")
        self.refused(third, "parked on", other=first)  # through the second job

    def test_a_job_with_no_builder_started_on_this_device_is_refused(self):
        jid = self.dead()
        self.L.slots[jid]["state"] = "queued"
        self.L._save(self.w.now)
        self.refused(jid, "no Builder", role="devops")
        del self.L.slots[jid]
        self.L._save(self.w.now)
        self.refused(jid, "no Builder", role="devops")

    def test_a_queued_hand_back_is_not_overwritten(self):
        jid = self.running(ticks=10 ** 6)
        os.makedirs(os.path.join(self.sd, "requests"), exist_ok=True)
        with open(os.path.join(self.sd, "requests", "%s.json" % jid), "w") as f:
            json.dump({"job_id": jid, "kind": "ci-handback"}, f)
        self.refused(jid, "ci-handback")
        self.assertEqual(self.kind_of(jid), "ci-handback")


if __name__ == "__main__":
    unittest.main()
