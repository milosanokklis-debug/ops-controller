"""Job 983da91b: a Builder that exited with a devops or helpmee flag up is resumed by the listener once that flag is
cleared, by anyone. Fake launcher, in-memory hub and stubbed gh; no live services."""
import json
import os
import unittest

from opsctl import qa
from opsctl.listen.common import AUX_MAX
from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, HEAD, PENDING, RED, URL, WatchCase


class ClearedCase(WatchCase):
    def builders(self):
        return [c for c, _ in self.launcher.launched if c.argv[c.argv.index("--agent") + 1] == "ops-builder"]

    def progress_texts(self, jid):
        return [p["text"] for p in self.w.progress if p["job_id"] == jid]

    def exited(self, kind="devops", rc=0):
        """A building job whose Builder set the flag and exited; Devops is running on it (devops flag only)."""
        jid = self.approved()
        self.devops = FakeHandle(ticks=10 ** 6, pid=901)
        self.launcher.add(FakeHandle(ticks=30, rc=rc, pid=900), *([self.devops] if kind == "devops" else []))
        self.run_for(10)
        self.w._set_flag(jid, kind, "gh auth fails", "owner")
        self.run_for(90)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=902))
        return jid

    def clear(self, jid, kind="devops"):
        self.w.person_clear_flag(jid, kind)
        if kind == "devops":
            self.devops.kill()

    def assert_resumed_once(self, jid):
        builders = self.builders()
        self.assertEqual(len(builders), 2, self.logs)
        argv, first = builders[1].argv, builders[0].argv
        self.assertEqual(argv[argv.index("--resume") + 1], first[first.index("--session-id") + 1])
        self.assertIn("flag on your job was cleared", builders[1].stdin)
        self.assertEqual(self.L.slots[jid]["state"], "running")
        notes = [t for t in self.progress_texts(jid) if "flag was cleared" in t]
        self.assertEqual(len(notes), 1, self.progress_texts(jid))


class ResumeTest(ClearedCase):
    def test_devops_flag_cleared_resumes_the_same_session_once(self):
        jid = self.exited()
        self.clear(jid)
        self.run_for(600)
        self.assert_resumed_once(jid)

    def test_helpmee_flag_cleared_resumes(self):
        jid = self.exited(kind="helpmee")
        self.clear(jid, "helpmee")
        self.run_for(600)
        self.assert_resumed_once(jid)

    def test_a_builder_that_exited_rc_1_is_resumed_too(self):
        jid = self.exited(rc=1)
        self.clear(jid)
        self.run_for(600)
        self.assert_resumed_once(jid)

    def test_flag_set_after_the_exit_is_marked_on_the_poll(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10, rc=1, pid=900))
        self.run_for(60)
        self.w._set_flag(jid, "helpmee", "stuck", "owner")
        self.run_for(60)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=902))
        self.clear(jid, "helpmee")
        self.run_for(600)
        self.assert_resumed_once(jid)

    def test_green_pr_in_review_is_resumed(self):
        jid = self.review_job(GREEN)
        self.w._set_flag(jid, "helpmee", "stuck", "owner")
        self.run_for(100)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=902))
        self.clear(jid, "helpmee")
        self.run_for(600)
        self.assert_resumed_once(jid)


class HeldTest(ClearedCase):
    def test_no_resume_while_another_hold_flag_is_up(self):
        jid = self.exited()
        self.w._set_flag(jid, "stalled", "builder dead", "watchdog")
        self.clear(jid)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=903))  # Devops for the stalled flag
        self.run_for(600)
        self.assertEqual(len(self.builders()), 1)

    def test_clearing_only_a_stalled_flag_does_not_resume(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10, rc=1, pid=900), FakeHandle(ticks=10, pid=901))
        self.w._set_flag(jid, "stalled", "idle", "watchdog")
        self.run_for(200)
        self.w.person_clear_flag(jid, "stalled")
        self.run_for(600)
        self.assertEqual(len(self.builders()), 1)
        self.assertEqual(self.L.slots[jid]["state"], "dead")

    def test_no_resume_while_devops_still_runs(self):
        jid = self.exited()
        self.w.person_clear_flag(jid, "devops")
        self.run_for(600)
        self.assertEqual(len(self.builders()), 1)
        self.devops.kill()
        self.run_for(100)
        self.assert_resumed_once(jid)

    def test_devops_restart_then_flag_clear_launches_once(self):
        jid = self.exited()
        d = os.path.join(self.sd, "requests")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "%s.json" % jid), "w") as f:
            json.dump({"job_id": jid, "note": "fixed"}, f)
        self.usage.near = True  # the request is kept while usage is near the limit
        self.clear(jid)
        self.run_for(200)
        self.assertEqual(len(self.builders()), 1)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.usage.near = False
        self.run_for(600)
        self.assertEqual(len(self.builders()), 2)
        self.assertIn("Devops restarted you", self.builders()[1].stdin)

    def test_no_resume_while_qa_is_pending(self):
        self.L = self.make(qa_kevin=True)
        self.L.usage_until = self.w.now + 10 ** 6  # no aux run starts, so only the pending request holds it
        jid = self.review_job(GREEN)
        self.w._set_flag(jid, "helpmee", "stuck", "owner")
        self.hub.progress(jid, qa.request_entry(URL, HEAD))
        self.run_for(100)
        self.clear(jid, "helpmee")
        self.run_for(600)
        self.assertEqual(len(self.builders()), 1)

    def test_red_or_conflicting_pr_stays_with_the_ci_watch(self):
        for view in ({"statusCheckRollup": RED}, {"mergeable": "CONFLICTING"}):
            with self.subTest(view=view):
                self.setUp()
                jid = self.review_job(GREEN)
                self.w._set_flag(jid, "helpmee", "stuck", "owner")
                self.run_for(100)
                self.gh.views[URL].update(view)
                self.run_for(70)  # past the listener's cached PR read
                self.launcher.add(FakeHandle(ticks=10 ** 6, pid=904))  # Devops for the CI flag
                self.clear(jid, "helpmee")
                self.run_for(600)
                self.assertEqual(len(self.builders()), 1)

    def test_pending_pr_waits_while_the_ci_watch_is_busy_with_it(self):
        jid = self.review_job(PENDING)
        self.L.ci[URL] = {"job_id": jid, "attempts": 1, "busy": True}
        self.w._set_flag(jid, "helpmee", "stuck", "owner")
        self.run_for(100)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=902))
        self.clear(jid, "helpmee")
        self.run_for(300)
        self.assertEqual(len(self.builders()), 1)
        self.gh.views[URL]["statusCheckRollup"] = GREEN
        self.run_for(200)
        self.assert_resumed_once(jid)

    def test_without_build_room_it_waits_in_resume(self):
        jid = self.exited()
        self.L.max_builds = 0
        self.clear(jid)
        self.run_for(300)
        self.assertEqual(self.L.slots[jid]["state"], "resume")
        self.assertEqual(len(self.builders()), 1)
        self.L.max_builds = 2
        self.run_for(100)
        self.assert_resumed_once(jid)

    def waiting_for_room(self, jid):
        """The flag is cleared while no build slot is free; the slot waits in `resume`."""
        self.L.max_builds = 0
        self.clear(jid, "helpmee")
        self.run_for(100)
        self.assertEqual(self.L.slots[jid]["state"], "resume")

    def test_a_hold_flag_raised_while_waiting_for_room_holds_the_resume(self):
        jid = self.exited(kind="helpmee")
        self.waiting_for_room(jid)
        self.launcher.handles.clear()
        devops = FakeHandle(ticks=10 ** 6, pid=907)
        self.launcher.add(devops)
        self.w._set_flag(jid, "stalled", "idle", "watchdog")
        self.L.max_builds = 2
        self.run_for(200)
        self.assertEqual(len(self.builders()), 1)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=908))
        self.w.person_clear_flag(jid, "stalled")
        devops.kill()
        self.run_for(200)
        self.assert_resumed_once(jid)

    def test_a_pr_turning_red_while_waiting_for_room_goes_to_the_ci_watch(self):
        jid = self.review_job(GREEN)
        self.w._set_flag(jid, "helpmee", "stuck", "owner")
        self.run_for(100)
        self.waiting_for_room(jid)
        devops = FakeHandle(ticks=10 ** 6, pid=909)
        self.launcher.add(devops)
        self.gh.views[URL]["statusCheckRollup"] = RED
        self.run_for(70)
        self.L.max_builds = 2
        self.run_for(200)
        self.assertEqual(len(self.builders()), 1)
        self.assertEqual(len(self.flags(jid, "devops")), 1)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=910))
        self.gh.views[URL]["statusCheckRollup"] = GREEN
        self.w.person_clear_flag(jid, "devops")
        devops.kill()
        self.run_for(200)
        self.assert_resumed_once(jid)

    def test_the_mark_survives_a_listener_restart(self):
        jid = self.exited()
        self.clear(jid)
        self.L = self.make()
        self.run_for(300)
        self.assert_resumed_once(jid)

    def test_a_failed_launch_is_not_retried_each_poll(self):
        jid = self.exited()
        self.launcher.handles.clear()
        self.clear(jid)
        self.run_for(900)
        self.assertEqual(len(self.builders()), 2)  # the one failed try
        self.assertEqual(self.L.slots[jid]["state"], "dead")


KILLED = "## The earlier Devops run was killed"


class KilledDevopsTest(ClearedCase):
    def devops_prompts(self):
        return [c.stdin for c, _ in self.launcher.launched if c.argv[c.argv.index("--agent") + 1] == "devops"]

    def killed_once(self):
        jid = self.exited()
        self.second = self.next_run_after(905)
        self.run_for(AUX_MAX + 60)
        self.assertTrue(self.devops.killed)
        return jid

    def test_the_next_try_is_told_the_earlier_run_was_killed(self):
        self.killed_once()
        first, second = self.devops_prompts()
        self.assertNotIn(KILLED, first)
        self.assertIn(KILLED, second)
        self.assertIn("killed after 60 min", second)

    def next_run_after(self, pid):
        self.launcher.handles.clear()
        handle = FakeHandle(ticks=10 ** 6, pid=pid)
        self.launcher.add(handle)
        return handle

    def asked_from_the_browser(self):
        jid = self.exited()
        self.w.now += 1
        self.hub.ask(jid, "HELPMEE (browser confirm): Click 'Create'?", audience="owner")
        return jid

    def answer(self):
        self.w.person_answer(self.w.questions[-1]["id"], "yes")
        self.run_for(32)

    def test_the_browser_answer_run_is_told_the_earlier_run_was_killed(self):
        self.asked_from_the_browser()
        self.next_run_after(905)
        self.run_for(AUX_MAX + 60)
        self.assertTrue(self.devops.killed)
        self.answer()
        _, second = self.devops_prompts()
        self.assertIn("owner's answer", second)
        self.assertIn(KILLED, second)

    def test_the_try_after_a_killed_browser_answer_run_is_told(self):
        self.asked_from_the_browser()
        browser = self.next_run_after(905)
        self.devops.kill()
        self.run_for(32)
        self.answer()
        self.next_run_after(906)
        self.run_for(AUX_MAX + 60)
        self.assertTrue(browser.killed)
        _, second, third = self.devops_prompts()
        self.assertNotIn(KILLED, second)
        self.assertNotIn("owner's answer", third)
        self.assertIn(KILLED, third)

    def test_a_killed_browser_answer_run_of_a_cleared_flag_is_not_told_to_a_new_flag(self):
        jid = self.asked_from_the_browser()
        browser = self.next_run_after(905)
        self.devops.kill()
        self.run_for(32)
        self.answer()
        third = self.next_run_after(906)
        self.run_for(AUX_MAX + 60)
        self.assertTrue(browser.killed)
        self.w.person_clear_flag(jid, "devops")
        third.kill()
        self.next_run_after(907)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=908))
        self.run_for(90)
        before = len(self.devops_prompts())
        self.w._set_flag(jid, "devops", "something new", "owner")
        self.run_for(90)
        self.assertEqual(len(self.devops_prompts()), before + 1, self.logs)
        self.assertNotIn(KILLED, self.devops_prompts()[-1])

    def test_a_second_browser_question_does_not_lose_the_kill_of_the_run_that_asked_it(self):
        jid = self.asked_from_the_browser()
        browser = self.next_run_after(905)
        self.devops.kill()
        self.run_for(32)
        self.answer()
        self.hub.ask(jid, "HELPMEE (browser confirm): Click 'Save'?", audience="owner")
        self.run_for(AUX_MAX + 60)
        self.assertTrue(browser.killed)
        self.next_run_after(906)
        self.answer()
        self.assertIn(KILLED, self.devops_prompts()[-1])
        self.assertEqual(len(self.devops_prompts()), 3, self.logs)

    def test_two_killed_tries_then_cleared_flags_resume_the_builder(self):
        jid = self.killed_once()
        self.run_for(AUX_MAX + 60)
        self.assertTrue(self.second.killed)
        self.assertEqual([f["kind"] for f in self.w.flags if f["job_id"] == jid], ["devops", "helpmee"])
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=906))
        self.w.person_clear_flag(jid, "devops")
        self.w.person_clear_flag(jid, "helpmee")
        self.run_for(600)
        self.assert_resumed_once(jid)
        self.assertNotIn("stalled", [f["kind"] for f in self.w.flags])


if __name__ == "__main__":
    unittest.main()
