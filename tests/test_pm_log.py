"""Job acf4b434: the listener reports to the hub what woke each board's project manager, its runs and its state (hub v3.121)."""
import json
import os
import unittest

from opsctl import state
from opsctl.hub import CliHub, HubError
from opsctl.listen.aux_agents import AUX_MAX
from opsctl.listen.common import _day
from tests.fakes import FakeHubCli, tmpdir
from tests.test_board_pm import ManagedProject, PmCase
from tests.test_listener import limit_log

SECRET = "The purple heron signs every invoice."


class PmLogCase(PmCase):
    def setUp(self):
        super().setUp()
        for i, h in enumerate(self.handles):
            h.out_path = os.path.join(self.tmp.name, "logs", "run-%d.jsonl" % i)

    def result(self, **row):
        """What the newest PM run wrote as its last line."""
        path = self.handles[len(self.launcher.launched) - 1].out_path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps({"type": "result", "is_error": False, **row}) + "\n")

    def failed_job(self, note=None):
        jid = self.waiting()
        self.run_for(40)
        self.closed(jid)
        if note:
            self.w.jobs[jid]["note"] = note
        self.run_for(60)
        return jid

    def steps(self, event=None):
        """(step, outcome) of the board's log, oldest first."""
        return [(s["step"], s.get("outcome")) for b, s in self.w.pm_steps if b == self.board and event in (None, s["event"])]

    def step(self, name):
        return [s for b, s in self.w.pm_steps if b == self.board and s["step"] == name][-1]

    def now_state(self):
        return self.w.pm_states[self.board]


class StandingBoardTest(PmLogCase):
    def test_ac_4_1_an_event_is_reported_as_queued_started_and_ended_with_its_job_and_times(self):
        jid = self.failed_job()
        event = "failed:%s" % jid
        self.assertEqual(self.steps(event), [("queued", None), ("started", None)])
        running = self.now_state()
        self.assertEqual({k: running["running"][k] for k in ("event", "kind", "job_id", "since")},
                         {"event": event, "kind": "failed", "job_id": jid, "since": self.step("started")["at"]})
        self.assertIn(jid, running["running"]["line"])
        self.assertEqual((running["waiting"], running["runs"], running["limit"], running["hold"]), (None, 1, 20, None))
        self.assertEqual(running["runs_day"], _day(self.w.now))
        self.result()
        self.end("pm")
        self.run_for(20)
        self.assertEqual(self.steps(event), [("queued", None), ("started", None), ("ended", "done")])
        ended = self.step("ended")
        self.assertEqual((ended["job_id"], ended["run_key"], ended["started_at"]), (jid, "run-0", self.step("started")["at"]))
        self.assertGreater(ended["at"], ended["started_at"])
        self.assertIsNone(self.now_state()["running"])
        self.assertEqual(self.now_state()["runs"], 1)

    def test_ac_4_2_a_run_with_an_error_or_killed_at_the_time_limit_failed(self):
        self.failed_job()
        self.result(is_error=True)
        self.end("pm")
        self.run_for(20)
        self.assertEqual(self.steps()[-1], ("ended", "failed"))
        self.failed_job()
        self.result()
        self.w.now += AUX_MAX
        self.run_for(20)
        self.assertEqual(self.steps()[-1], ("ended", "failed"))

    def test_ac_4_2_a_run_without_a_result_is_unknown(self):
        self.failed_job()
        self.end("pm")
        self.run_for(20)
        self.assertEqual(self.steps()[-1], ("ended", "unknown"))

    def test_ac_4_3_a_run_stopped_by_the_usage_limit_goes_back_to_waiting_and_is_not_counted(self):
        jid = self.failed_job()
        limit_log(self.handles[0].out_path, self.w.now + 3600)
        self.end("pm")
        self.run_for(60)
        self.assertEqual(self.steps()[-1], ("ended", "stopped"))
        s = self.now_state()
        self.assertEqual((s["running"], s["runs"], s["hold"], s["waiting"]["count"]), (None, 0, "usage", 1))
        self.assertEqual(s["waiting"]["since"], self.step("queued")["at"])
        self.w.now += 4000
        self.run_for(60)
        self.result()
        self.end("pm")
        self.run_for(60)
        self.assertEqual(self.steps("failed:%s" % jid), [("queued", None), ("started", None), ("ended", "stopped"),
                                                         ("started", None), ("ended", "done")])
        self.assertEqual((self.now_state()["waiting"], self.now_state()["runs"]), (None, 1))

    def test_ac_4_4_an_event_over_the_daily_limit_is_reported_as_dropped(self):
        jid = self.waiting()
        self.run_for(40)
        self.L.pm_runs[self.board] = [_day(self.w.now), 20]
        self.closed(jid)
        self.run_for(60)
        self.assertEqual(self.steps(), [("queued", None), ("dropped", "capped")])
        self.assertEqual((self.now_state()["runs"], self.now_state()["waiting"]), (20, None))

    def test_ac_4_5_a_flag_that_is_gone_before_its_run_is_dropped(self):
        self.failed_job()
        jid = self.waiting()
        self.w._set_flag(jid, "devops", "npm install fails", "device:d1")
        self.run_for(60)
        self.assertEqual(self.now_state()["waiting"]["count"], 1)
        self.w._clear_flag(jid, "devops", "device:d1")
        self.end("pm")
        self.run_for(60)
        self.assertEqual(self.step("dropped")["outcome"], "gone")
        self.assertEqual(self.step("dropped")["kind"], "devops")

    def test_ac_4_5_a_job_open_again_before_its_run_is_dropped_and_one_that_ran_is_not(self):
        ran = self.failed_job()
        jid = self.failed_job()
        for j in (ran, jid):
            self.w.jobs[j]["state"] = "awaiting_approval"
        self.run_for(60)
        self.assertEqual(self.steps("failed:%s" % jid), [("queued", None), ("dropped", "gone")])
        self.assertEqual(self.steps("failed:%s" % ran), [("queued", None), ("started", None)])

    def test_ac_4_5_a_problem_that_came_back_twice_is_dropped_as_returned_once(self):
        jid = self.building()
        self.flagged(jid, "stalled", "no activity", 2)
        self.w._set_flag(jid, "stalled", "no activity", "device:d1")
        self.run_for(200)
        self.assertEqual([s for s in self.steps() if s[0] == "dropped"], [("dropped", "returned")])

    def test_ac_4_5_a_run_that_could_not_start_is_dropped(self):
        jid = self.waiting()
        self.run_for(40)
        self.L.prepare = lambda job, role: (_ for _ in ()).throw(OSError("disk full"))
        self.w._set_flag(jid, "devops", "npm install fails", "device:d1")
        self.run_for(60)
        self.assertEqual(self.steps(), [("queued", None), ("dropped", "not_started")])

    def test_ac_4_5_an_event_whose_start_failed_waits_with_the_reason(self):
        self.L.prepare = lambda job, role: (_ for _ in ()).throw(OSError("disk full"))
        self.failed_job()
        self.assertEqual(self.steps(), [("queued", None)])
        self.assertEqual((self.now_state()["hold"], self.now_state()["waiting"]["count"]), ("retry", 1))

    def test_ac_4_6_a_run_that_ended_while_the_listener_was_down_is_reported_once(self):
        self.failed_job()
        self.result()
        self.end("pm")
        for _ in range(2):
            self.restart_listener()
            self.run_for(60)
        self.assertEqual([s for s in self.steps() if s[0] == "ended"], [("ended", "done")])
        self.assertEqual(len([1 for _, _, b in self.w.pm_reports for s in b["steps"] if s["step"] == "ended"]), 1)

    def test_ac_4_7_a_report_the_hub_did_not_take_is_sent_again_as_it_was(self):
        self.w.pm_refuses = HubError("down", 500)
        self.failed_job()
        self.assertEqual(self.roles(), ["pm"], "the run starts all the same")
        self.assertEqual(self.steps(), [])
        self.assertLessEqual(len(self.w.pm_reports), 2, "not on every tick")
        self.restart_listener()
        self.w.pm_refuses = None
        self.run_for(300)
        self.assertEqual(self.steps()[:2], [("queued", None), ("started", None)])
        self.assertLess(self.step("started")["at"], self.w.pm_reports[-1][2]["state"]["at"])

    def test_ac_4_7_the_wait_after_a_used_up_quota_is_the_hubs(self):
        self.w.pm_refuses = HubError("quota", 503, {"error": "d1_quota"}, 7200)
        self.failed_job()
        self.run_for(3000)
        self.assertEqual(len(self.w.pm_reports), 1)

    def test_ac_4_7_any_error_of_the_report_leaves_the_tick_alone(self):
        self.w.pm_refuses = ValueError("not a hub error")
        self.failed_job()
        self.assertEqual(self.roles(), ["pm"])

    def test_ac_4_7_a_board_the_hub_does_not_know_holds_nothing_back(self):
        self.w.no_boards.add("old-board")
        self.L.tick(self.w.now)
        self.L.pm_runs["old-board"] = [_day(self.w.now), 3]
        self.failed_job()
        self.assertEqual(self.steps(), [("queued", None), ("started", None)])
        self.run_for(600)
        self.assertEqual(len([1 for _, b, _ in self.w.pm_reports if b == "old-board"]), 1)

    def test_ac_4_8_a_hub_without_the_route_is_asked_rarely_and_nothing_is_logged(self):
        self.w.pm_log_routes = False
        self.failed_job()
        self.run_for(1200)
        self.assertEqual(len(self.w.pm_reports), 1)
        self.assertEqual([m for m in self.logs if "log" in m and "manager" in m and "report" in m], [])
        self.w.pm_log_routes = True
        self.run_for(3600)
        self.assertEqual(self.steps()[:2], [("queued", None), ("started", None)])

    def test_ac_4_8_the_backlog_is_bounded(self):
        self.w.pm_log_routes = False
        self.failed_job()
        for i in range(300):
            self.L._pm_step(self.board, {"event": "failed:%d" % i, "kind": "failed", "line": "l", "job_id": None}, "queued", self.w.now)
        self.run_for(2)
        saved = state.load(self.sd)["listener"]["pm_steps"]
        self.assertEqual(len(saved), 200)
        self.assertEqual(saved[-1][1]["event"], "failed:299")
        self.w.pm_log_routes = True
        self.run_for(3700)
        self.assertEqual(len([1 for _, s in self.w.pm_steps if s["line"] == "l"]), 200)
        self.assertLessEqual(max(len(b["steps"]) for _, _, b in self.w.pm_reports), 20)

    def test_ac_4_9_ticks_without_a_change_send_nothing(self):
        self.failed_job()
        sent = len(self.w.pm_reports)
        self.assertLessEqual(sent, 4)
        self.run_for(600)
        self.assertEqual(len(self.w.pm_reports), sent)
        self.restart_listener()
        self.run_for(60)
        self.assertEqual(len(self.w.pm_reports), sent)

    def test_ac_4_10_no_report_holds_an_events_text_a_log_path_or_a_session(self):
        self.failed_job(note=SECRET)
        self.w.owner_message(self.board, SECRET)
        self.run_for(60)
        self.result(result=SECRET)
        self.end("pm")
        self.run_for(120)
        self.assertIn(SECRET, self.said(0) + self.said(1))
        sent = json.dumps(self.w.pm_reports)
        self.assertIn("message:", sent)
        for private in ("purple heron", self.tmp.name, self.L.aux.popitem()[1]["session_id"]):
            self.assertNotIn(private, sent)

    def test_ac_4_11_an_event_from_before_the_update_waits_since_an_unknown_time(self):
        self.failed_job()
        jid = self.waiting()
        self.run_for(40)
        self.closed(jid)
        self.run_for(60)
        for e in self.L.pm_q.values():
            e.pop("at", None)
        self.L.aux["%s:pm" % self.w.pm_steps[0][1]["job_id"]].pop("event", None)
        self.run_for(5)
        self.assertIsNone(self.now_state()["waiting"]["since"])
        self.assertEqual(self.now_state()["running"]["kind"], "failed")


class ManagedProjectTest(ManagedProject, PmLogCase):
    def test_ac_4_4_an_event_over_the_daily_limit_waits_with_the_state_at_its_limit(self):
        jid = self.waiting()
        self.run_for(40)
        self.L.pm_runs[self.board] = [_day(self.w.now), 20]
        self.closed(jid)
        self.run_for(200)
        self.assertEqual(self.steps("failed:%s" % jid), [("queued", None)])
        s = self.now_state()
        self.assertEqual((s["runs"], s["limit"], s["running"]), (20, 20, None))
        self.assertGreaterEqual(s["waiting"]["count"], 1)

    def test_ac_4_12_a_board_whose_manager_had_nothing_to_do_yet_reports_its_state(self):
        self.run_for(120)
        s = self.now_state()
        self.assertEqual((s["running"], s["waiting"], s["runs"], s["runs_day"], s["hold"]), (None, None, 0, None, None))


class HubCallTest(unittest.TestCase):
    def test_ac_4_13_the_call_posts_the_steps_and_the_state_of_one_board(self):
        tmp = tmpdir()
        self.addCleanup(tmp.cleanup)
        fake = FakeHubCli(tmp.name)
        fake.respond("POST", "/boards/b1/pm-log", (200, {"stored": 1}))
        hub = CliHub(cli=fake.path, env=fake.env)
        hub.report_pm("b1", [{"step": "queued"}], None)
        hub.report_pm("b1", [], {"runs": 1})
        self.assertEqual([json.loads(c[3]) for c in fake.calls()], [{"steps": [{"step": "queued"}]}, {"state": {"runs": 1}}])
