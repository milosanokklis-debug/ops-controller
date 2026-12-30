"""Job aa34a934, step 6: a project manager (PM) that cannot run leaves nothing unseen. The owner gets one notice per board
that says why and what waits; everything stays queued and goes to the PM when he runs again."""
import json
import os

from opsctl import owner_path
from opsctl.listen.common import AUX_MAX
from tests import test_board_pm
from tests.test_listener import limit_log

WAITING = ("the staging host is gone", "which plan do we buy", "the domain ends in May")


class PmDown:
    def setUp(self):
        super().setUp()
        self.jid = self.waiting()
        self.run_for(40)

    def three_wait(self):
        for text in WAITING:
            owner_path.keep(self.sd, self.w.jobs[self.jid], "helpmee", text)

    def runs_end(self, rc, ticks=1):
        """Every PM run from here on lasts `ticks` polls and exits with rc."""
        for h in self.handles[len(self.launcher.launched):]:
            h.rc, h.ticks = rc, ticks

    def one_notice(self, why):
        (f,) = self.helpmees()
        self.assertTrue(f["reason"].startswith("PM limit: project manager: "), f)
        for part in (why, self.board) + WAITING:
            self.assertIn(part, f["reason"])
        self.assertLess(len(f["reason"]), 1000, "the hub cuts it there")

    def all_wait_then_run(self, why):
        """Through many polls and a restart: one notice, nothing lost; then the PM runs again and gets all three."""
        self.run_for(3 * 3600)
        self.one_notice(why)
        self.restart_listener()
        self.run_for(3 * 3600)
        self.one_notice(why)
        self.assertEqual(len(owner_path.items(self.sd)), 3)
        before = len(self.pms())
        self.runs_again()
        for _ in range(75):  # a run that hangs is stopped first, and the next one is due an hour later
            if len(self.pms()) == before:
                self.run_for(100)
        self.assertEqual(len(self.pms()), before + 1)
        for text in WAITING:
            self.assertIn(text, self.said())
        self.one_notice(why)

    def runs_again(self):
        self.runs_end(0, 10 ** 7)

    def test_a_pm_that_crashes(self):
        self.runs_end(1)
        self.three_wait()
        self.all_wait_then_run("crashed")
        self.assertLessEqual(len(self.pms()), 10, "it backs off")

    def test_a_pm_that_cannot_start(self):
        prepare = self.L.prepare

        def broken(job, role):
            raise OSError("disk full")
        self.L.prepare = broken
        self.three_wait()
        self.run_for(3 * 3600)
        self.one_notice("disk full")
        self.restart_listener()
        self.L.prepare = broken
        self.run_for(3 * 3600)
        self.one_notice("disk full")
        self.assertEqual((self.pms(), len(owner_path.items(self.sd))), ([], 3))
        self.L.prepare = prepare
        self.run_for(3700)
        for text in WAITING:
            self.assertIn(text, self.said())

    def test_a_pm_that_never_ends(self):
        self.three_wait()
        self.all_wait_then_run("%d minutes" % (AUX_MAX // 60))

    def test_the_daily_limit(self):
        self.use_up()
        self.three_wait()
        self.run_for(600)
        self.restart_listener()
        self.run_for(600)
        self.one_notice("20 runs of today")
        self.assertEqual((self.pms(), len(owner_path.items(self.sd))), ([], 3))
        self.w.now += 86400
        self.run_for(60)
        for text in WAITING:
            self.assertIn(text, self.said())

    def test_a_dead_job_waits_for_the_next_day_at_the_limit(self):
        """The hub pushes no `Job dead` on a board with a PM, so nobody else tells of it."""
        self.use_up()
        self.closed(self.jid, "dead")
        self.run_for(600)
        self.assertEqual(self.pms(), [])
        self.w.now += 86400
        self.run_for(60)
        self.assertEqual(self.kinds_of_pms(), ["dead"])

    def use_up(self):
        test_board_pm.Events.use_up(self)

    def test_one_crash_is_no_notice_and_a_good_run_starts_the_count_again(self):
        self.three_wait()
        for _ in range(2):
            self.runs_end(1)
            self.run_for(60)
            self.runs_end(0)
            self.run_for(400)
            self.assertEqual(self.L.pm_down, {})
        self.assertEqual([f for f in self.helpmees() if "crashed" in f["reason"]], [])

    def test_a_crash_is_no_try_on_the_item_but_counts_for_the_day(self):
        self.runs_end(1)
        self.three_wait()
        self.run_for(3 * 3600)
        self.assertEqual(sum(self.L.pm_tries.values()), 0)
        self.assertEqual(self.L.pm_runs[self.board][1], len(self.pms()))

    def test_an_owner_message_and_a_failed_job_run_again_after_a_crash(self):
        other = self.waiting()
        self.run_for(40)
        self.runs_end(1)
        self.w.owner_message(self.board, "Move the docs job up")
        self.closed(other)
        self.run_for(3 * 3600)
        (f,) = self.helpmees()
        self.assertIn("Move the docs job up", f["reason"])
        self.assertIn("failed:" + other, f["reason"])
        self.restart_listener()
        self.runs_again()
        self.run_for(3700)
        self.assertIn("Move the docs job up", self.said())
        self.end("pm")
        self.run_for(60)
        self.assertEqual(self.kinds_of_pms()[-1], "failed")

    def test_a_question_still_goes_to_steven_when_the_pm_crashes(self):
        jid = self.building()
        i = len(self.launcher.launched)
        self.handles[i].rc, self.handles[i].ticks = 1, 1
        self.hub.ask(jid, "which port does the API use?")
        self.run_for(120)
        self.assertEqual(self.roles()[-2:], ["pm", "steven"])

    def test_a_run_that_was_cut_while_the_listener_was_down(self):
        self.three_wait()
        for _ in range(2):
            i = len(self.launcher.launched)
            log = self.handles[i].out_path = os.path.join(self.tmp.name, "cut-%d.json" % i)
            with open(log, "w") as f:
                f.write(json.dumps({"type": "system"}) + "\n")
            self.run_for(400)
            self.end("pm")
            self.restart_listener()
            self.run_for(20)
        self.one_notice("crashed")

    def test_a_usage_hold_adds_no_notice(self):
        self.three_wait()
        for h in self.handles:
            h.rc, h.ticks = 1, 1
            h.out_path = limit_log(os.path.join(self.tmp.name, "logs", "pm.json"), self.w.now + 4 * 3600)
        self.run_for(3 * 3600)
        self.assertEqual((self.helpmees(), len(self.pms()), len(owner_path.items(self.sd))), ([], 1, 3))

    def test_an_expired_login_adds_no_notice(self):
        self.three_wait()
        self.runs_end(1)
        self.L._login_hit = lambda *a: setattr(self.L, "login_hold", {
            "jobs": [], "refused": [], "asked": True, "repeats": 0, "probe_at": self.w.now + 10 ** 6}) or True
        self.run_for(3 * 3600)
        self.assertEqual([f for f in self.helpmees() if "project manager" in f["reason"]], [])
        self.assertEqual((len(self.pms()), self.L.pm_down), (1, {}))


class ProjectPmDown(PmDown, test_board_pm.ManagedProject, test_board_pm.PmCase):
    pass


class StandingPmDown(PmDown, test_board_pm.PmCase):
    pass
