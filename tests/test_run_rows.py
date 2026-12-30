"""Contract v3.18 wiring: run rows from the listener and the lane console, and the usage windows push."""
import json
import os

from opsctl.usage import utc
from tests import test_console as tc
from tests.fakes import FakeHandle
from tests.test_listener import SIDS, Case, T0
from tests.test_runs import MARK, res

LEFT = {"five_hour": {"pct": 42.0, "resets_at": 1796003600, "status": "allowed"}}


def logged(dirname, name, *lines):
    p = os.path.join(dirname, name)
    with open(p, "w") as f:
        f.write("\n".join(lines) + "\n")
    return p


class Rows(Case):
    def handle(self, name, pid, ticks=10 ** 6, rc=0, *lines):
        h = FakeHandle(ticks=ticks, rc=rc, pid=pid)
        h.out_path = logged(self.tmp.name, name, *lines)
        return h

    def rows(self, role=None):
        return [r for r in getattr(self.hub, "runs", []) if role in (None, r["role"])]

    def checks(self, rows, key, role, jid):
        self.assertEqual([r["run_key"] for r in rows], [key, key])
        self.assertEqual([r["role"] for r in rows], [role, role])
        self.assertEqual([r["job_id"] for r in rows], [jid, jid])
        self.assertEqual(set(rows[0]), {"run_key", "role", "job_id", "started_at", "agent"})  # the start row has no counts
        self.assertEqual(rows[0]["agent"], rows[1]["agent"])
        self.assertEqual((rows[1]["outcome"], rows[1]["input_tokens"], rows[1]["cost_usd"]), ("done", 7, 0.5))


class ListenerRowsTest(Rows):
    def test_qualifier_and_builder_rows_at_launch_and_reap(self):
        jid = self.qualifying()
        self.launcher.add(self.handle("1-1.json", 101, 5, 0, res(7, 1, 0, 0, 9.0, 0.5)))
        self.run_for(20)
        self.checks(self.rows("qualifier"), "1-1", "qualifier", jid)
        jb = self.approved()
        self.launcher.add(self.handle("2-1.json", 102, 5, 0, res(7, 1, 0, 0, 9.0, 0.5)))
        self.run_for(20)
        self.checks(self.rows("builder"), "2-1", "builder", jb)

    def test_steven_and_devops_rows(self):
        from tests.test_steven import Step6
        jid = Step6.builder_waiting(self, extra=(self.handle("3-1.json", 402, 5, 0, res(7, 1, 0, 0, 9.0, 0.5)),))
        self.run_for(60)
        self.checks(self.rows("steven"), "3-1", "steven", jid)
        self.hub.set_flag(jid, "stalled", "x")
        self.launcher.add(self.handle("4-1.json", 403, 5, 0, res(7, 1, 0, 0, 9.0, 0.5)))
        self.run_for(60)
        self.checks(self.rows("devops"), "4-1", "devops", jid)

    def test_a_hung_aux_run_is_reported_killed(self):
        from opsctl.listen.common import AUX_MAX
        from tests.test_steven import Step6
        Step6.builder_waiting(self, extra=(self.handle("5-1.json", 402),))
        self.run_for(30)
        self.run_for(AUX_MAX + 60)
        r = self.rows("steven")
        self.assertEqual([x["outcome"] for x in r[1:]], ["killed"])

    def test_adopted_slot_that_ended_while_down(self):
        jid = self.approved()
        self.launcher.add(self.handle("6-1.json", 301, 10 ** 6, 0, res(7, 1, 0, 0, 9.0, 0.5)))
        self.run_for(10)
        self.run_for(5, L=self.make())  # pid 301 is not alive: it ended while the listener was down
        self.checks(self.rows("builder"), "6-1", "builder", jid)

    def test_adopted_aux_run_reports_at_its_end(self):
        from tests.test_steven import Step6
        jid = Step6.builder_waiting(self, extra=(self.handle("7-1.json", 402),))
        self.run_for(30)
        self.alive[402] = True
        L2 = self.make()
        self.run_for(5, L=L2)
        self.assertEqual(len(self.rows("steven")), 1)
        self.alive[402] = False
        logged(self.tmp.name, "7-1.json", res(7, 1, 0, 0, 9.0, 0.5))
        self.run_for(5, L=L2)
        self.checks(self.rows("steven"), "7-1", "steven", jid)

    def test_a_dropped_running_run_gets_its_final_row(self):
        jid = self.approved()
        h = self.handle("8-1.json", 104, 10 ** 6, 0, res(7, 1, 0, 0, 9.0, 0.5))
        self.launcher.add(h)
        self.run_for(10)
        self.assertEqual(len(self.rows("builder")), 1)
        self.L._drop(jid, "lease lost", T0 + 50)  # lease lost, job gone, merged...: no reap will come
        self.checks(self.rows("builder"), "8-1", "builder", jid)
        self.assertEqual(self.rows("builder")[1]["ended_at"], utc(T0 + 50))

    def test_a_restarted_run_gets_its_final_row(self):
        jid = self.approved()
        self.launcher.add(self.handle("9-1.json", 105, 10 ** 6, 0, res(7, 1, 0, 0, 9.0, 0.5)))
        self.run_for(10)
        d = os.path.join(self.sd, "requests")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "%s.json" % jid), "w") as f:
            json.dump({"job_id": jid, "note": "restart"}, f)
        self.launcher.add(self.handle("9-2.json", 106))
        self.run_for(60)
        keys = [(r["run_key"], "ended_at" in r) for r in self.rows("builder")]
        self.assertEqual(keys, [("9-1", False), ("9-1", True), ("9-2", False)])

    def test_an_aux_run_that_ended_while_down_gets_its_final_row(self):
        from tests.test_steven import Step6
        jid = Step6.builder_waiting(self, extra=(self.handle("10-1.json", 402, 10 ** 6, 0, res(7, 1, 0, 0, 9.0, 0.5)),))
        self.run_for(30)
        self.assertEqual(len(self.rows("steven")), 1)
        self.run_for(5, L=self.make())  # pid 402 is not alive: it ended while the listener was down
        self.checks(self.rows("steven"), "10-1", "steven", jid)

    def test_no_log_no_row_and_failures_never_raise(self):
        self.approved()
        self.launcher.add(FakeHandle(ticks=5, pid=103))  # a fake with no out_path
        self.run_for(20)
        self.assertEqual(self.rows(), [])
        logs = []
        L = self.make(log=logs.append)
        self.hub.post_run = lambda body: 1 / 0
        L._run_row("builder", "j", "/x/1-1.json", T0)
        self.assertTrue([m for m in logs if "run row not sent" in m])
        self.hub.post_run = lambda body: False
        L._run_row("builder", "j", "/x/1-1.json", T0)
        self.assertTrue([m for m in logs if "refused" in m])


class ResumedRunCostTest(Rows):
    """A resumed session's total holds the cost of its earlier runs: its row never carries that total."""

    def resumed(self, ticks=10 ** 6):
        """A Builder that ended early and was resumed; its second log has only the session's total."""
        jid = self.approved()
        self.launcher.add(self.handle("50-1.json", 501, 3, 0, res(7, 1, 0, 0, 0.60)))
        self.launcher.add(self.handle("50-2.json", 502, ticks, 0, res(7, 1, 0, 0, 0.90)))
        for _ in range(60):
            self.run_for(5)
            if len(self.launcher.launched) == 2:
                break
        self.assertIn("--resume", self.launcher.launched[1][0].argv)
        return jid

    def ends(self):
        return [(r["run_key"], r.get("cost_usd")) for r in self.rows("builder") if "ended_at" in r]

    def test_at_its_end(self):
        self.resumed(ticks=3)
        self.run_for(20)
        self.assertEqual(self.ends()[:2], [("50-1", 0.60), ("50-2", None)])

    def test_when_it_ended_while_the_listener_was_down(self):
        self.resumed()
        self.run_for(5, L=self.make())
        self.assertEqual(self.ends(), [("50-1", 0.60), ("50-2", None)])

    def test_when_it_ends_after_a_listener_restart(self):
        self.resumed()
        self.alive[502] = True
        L2 = self.make()
        self.run_for(5, L=L2)
        self.alive[502] = False
        self.run_for(5, L=L2)
        self.assertEqual(self.ends(), [("50-1", 0.60), ("50-2", None)])

    def test_when_its_slot_is_dropped(self):
        jid = self.resumed()
        self.L._drop(jid, "lease lost", T0 + 500)
        self.assertEqual(self.ends(), [("50-1", 0.60), ("50-2", None)])

    def test_when_it_is_restarted_by_a_request(self):
        jid = self.resumed()
        d = os.path.join(self.sd, "requests")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "%s.json" % jid), "w") as f:
            json.dump({"job_id": jid, "note": "restart"}, f)
        self.launcher.add(self.handle("50-3.json", 503))
        self.run_for(60)
        self.assertEqual(self.ends(), [("50-1", 0.60), ("50-2", None)])


class WindowsTest(Case):
    def sent(self):
        return getattr(self.hub, "windows", [])

    def test_sent_on_change_and_throttled(self):
        data = {}
        self.usage._load = lambda: data
        data["stream"] = {"at": T0 - 10, "windows": LEFT}
        self.L._check_usage(T0)
        self.L._check_usage(T0 + 30)
        self.assertEqual(len(self.sent()), 1)
        self.assertEqual(self.sent()[0], (LEFT, "stream", utc(T0 - 10)))
        self.L._check_usage(T0 + 301)  # the same reading, 5 min later
        self.assertEqual(len(self.sent()), 2)
        data["statusline"] = {"at": T0 + 100, "windows": {"seven_day": {"pct": 5000, "resets_at": 1, "status": "x" * 50}}}
        self.L._check_usage(T0 + 302)  # newer reading, another source: at once, clamped and cut
        w, src, _ = self.sent()[-1]
        self.assertEqual((src, w["seven_day"]["pct"], len(w["seven_day"]["status"]), list(w)), ("statusline", 1000, 32,
                                                                                                ["seven_day"]))

    def test_refusal_does_not_raise_or_change_the_flags(self):
        self.usage._load = lambda: {"stream": {"at": T0, "windows": LEFT}}
        self.hub.put_usage_windows = lambda **kw: False
        self.usage.near = True
        self.L._check_usage(T0)
        self.assertEqual(self.L.near_sent, "near_limit")
        self.hub.put_usage_windows = lambda **kw: 1 / 0
        self.L._check_usage(T0 + 400)  # logged, not raised


class ConsoleRowsTest(tc.Case):
    def finish_turn(self):
        self.start_owner_turn()
        self.proc().write(res(7, 1, 0, 0, 9.0, 0.5))
        self.proc().exit(0)
        self.run_for(5)

    def test_rows_at_start_and_finish_without_the_turn_token(self):
        self.finish_turn()
        a, b = self.hub.runs
        self.assertEqual((a["role"], a["job_id"], a["run_key"]), ("console", None, "claude-1"))
        self.assertEqual(set(a), {"run_key", "role", "job_id", "started_at", "agent"})
        self.assertEqual(a["agent"], "lane-console")
        self.assertEqual((b["run_key"], b["outcome"], b["input_tokens"], b["cost_usd"]), ("claude-1", "done", 7, 0.5))
        self.assertNotIn(("post_run", "tok-1"), self.hub.calls)
        self.assertNotIn("tok-1", json.dumps(self.hub.runs))

    def test_a_turn_left_from_before_a_restart_gets_its_final_row(self):
        self.start_owner_turn()
        self.proc().write(res(7, 1, 0, 0, 9.0, 0.5))
        self.run_for(1)
        self.assertEqual(len(self.hub.runs), 1)
        self.run_for(3, C=self.make())  # a new runner finds the old turn in its state file
        a, b = self.hub.runs
        self.assertEqual((b["run_key"], b["role"], b["input_tokens"], b["cost_usd"]), (a["run_key"], "console", 7, 0.5))
        self.assertIn("ended_at", b)

    def resumed_turn(self):
        self.hub.session_id = "S1"
        self.transcripts.add("S1")
        self.seed("S1")
        self.start_owner_turn()
        self.assertIn("--resume", self.argv())
        self.proc().write(res(7, 1, 0, 0, 0.60))

    def test_a_resumed_turn_never_reports_the_sessions_total_as_its_cost(self):
        self.resumed_turn()
        self.proc().exit(0)
        self.run_for(5)
        self.assertEqual([r.get("cost_usd") for r in self.hub.runs if "ended_at" in r], [None])

    def test_a_resumed_turn_left_from_before_a_restart_neither(self):
        self.resumed_turn()
        self.run_for(1)
        self.run_for(3, C=self.make())
        self.assertEqual([r.get("cost_usd") for r in self.hub.runs if "ended_at" in r], [None])

    def test_a_turn_continued_after_the_usage_limit_reports_the_first_part_only(self):
        self.start_owner_turn()
        self.proc().write({"type": "rate_limit_event",
                           "rate_limit_info": {"status": "rejected", "resetsAt": self.now + 600}})
        self.proc().write(res(7, 1, 0, 0, 0.60, is_error=True, result="You've hit your limit \u00b7 resets 3pm"))
        self.proc().exit(1)
        self.run_for(800)
        self.assertIn("--resume", self.argv())
        self.proc().write(res(7, 1, 0, 0, 0.90))
        self.proc().exit(0)
        self.run_for(5)
        self.assertEqual([r.get("cost_usd") for r in self.hub.runs if "ended_at" in r], [0.60, None])

    def test_a_404_drops_the_row_and_the_turn_goes_on(self):
        self.hub.run_status = 404
        self.finish_turn()
        self.assertEqual(self.C.rows, [])
        self.assertEqual([f[1] for f in self.hub.finished], ["done"])

    def test_unreachable_rows_are_kept_up_to_a_few_and_sent_later(self):
        self.hub.down = True
        self.hub.owner("hi")
        self.C.tick(self.now)
        self.hub.down = False
        self.start_owner_turn()
        self.run_for(1)  # the next tick sends the start row
        self.assertEqual(len(self.hub.runs), 1)
        self.C.rows = [{"run_key": str(i)} for i in range(30)]
        self.C._row(self.C.terminals[1].turn)
        self.assertEqual(len(self.C.rows), 20)


class LogNamesTest(tc.Case):
    def test_console_logs_never_share_a_name_or_run_key_with_listener_logs(self):
        # Both launchers write to the same logs dir and both count from 1, so in the same second the names would clash.
        import tempfile
        from opsctl.claude import Command
        from opsctl.proc import ProcLauncher
        with tempfile.TemporaryDirectory() as d:
            cmd = Command(argv=["true"], cwd=d, stdin="")
            a = ProcLauncher(d).launch(cmd, dict(os.environ))
            b = ProcLauncher(d, prefix="console-").launch(cmd, dict(os.environ))
            a.popen.wait()
            b.popen.wait()
            self.assertNotEqual(a.out_path, b.out_path)
            self.assertTrue(os.path.basename(b.out_path).startswith("console-"))
            from opsctl import runs
            self.assertNotEqual(runs.run_report("builder", "j", a.out_path, T0)["run_key"],
                                runs.run_report("console", None, b.out_path, T0)["run_key"])


class AgentRowsTest(Rows):
    """hub-lane-controller step 5: a run's final row names the agent that ran (contract v3.41)."""

    def row(self, jid, name):
        log = logged(self.tmp.name, name, res(7, 1, 0, 0, 9.0, 0.5))
        self.L._run_row("builder", jid, log, T0, T0 + 10)
        return self.rows("builder")[-1]

    def test_builder_row_names_the_jobs_agent(self):
        jid = self.approved(agent="ui-layout")
        self.L.jobs[jid] = dict(self.w.jobs[jid])
        self.assertEqual(self.row(jid, "11-1.json")["agent"], "ui-layout")

    def test_a_launched_builder_ends_with_its_agent(self):
        jid = self.approved()
        self.launcher.add(self.handle("12-1.json", 107, 5, 0, res(7, 1, 0, 0, 9.0, 0.5)))
        self.run_for(20)
        self.assertEqual([(r["job_id"], r.get("agent")) for r in self.rows("builder")],
                         [(jid, "ops-builder"), (jid, "ops-builder")])

    def test_no_job_reads_the_roles_default_agent(self):
        self.assertEqual(self.row("unknown-job", "13-1.json")["agent"], "ops-builder")


class JobLookupMissTest(Rows):
    """Job 839dfb2e step 2: a run row names the role's default agent when the job is not in self.jobs."""

    def post(self, role, name, ended=None, killed=False):
        log = logged(self.tmp.name, name, res(7, 1, 0, 0, 9.0, 0.5))
        self.L._run_row(role, "missing-job", log, T0, ended, killed)
        return self.hub.runs[-1]

    def test_start_row_of_every_listener_role(self):
        want = {"builder": "ops-builder", "qualifier": "qualifier", "steven": "bigbosssteven", "devops": "devops",
                "auditor": "agent-audit"}
        for i, (role, agent) in enumerate(want.items()):
            self.assertEqual(self.post(role, "20-%d.json" % i)["agent"], agent, role)

    def test_killed_end_row(self):
        b = self.post("builder", "21-1.json", T0 + 10, killed=True)
        self.assertEqual((b["agent"], "ended_at" in b), ("ops-builder", True))

    def test_qa_kevin_start_and_end_rows(self):
        rows = [self.post("qa-kevin", "22-1.json"), self.post("qa-kevin", "22-1.json", T0 + 10)]
        self.assertEqual([(r["role"], r["agent"]) for r in rows], [("qa", "qa-kevin"), ("qa", "qa-kevin")])


class ConsoleAgentRowsTest(tc.Case):
    def test_console_row_names_lane_console(self):
        self.start_owner_turn()
        self.proc().write(res(7, 1, 0, 0, 9.0, 0.5))
        self.proc().exit(0)
        self.run_for(5)
        self.assertEqual(self.hub.runs[-1]["agent"], "lane-console")


class EveryReporterHasAnAgentTest(Rows):
    """Job 839dfb2e step 3: no reporter path posts a row without a valid agent."""

    def test_every_role_start_and_end_with_a_job_lookup_miss(self):
        from opsctl import console, runs
        for i, role in enumerate(runs.ROLES):
            log = logged(self.tmp.name, "30-%d.json" % i, res(7, 1, 0, 0, 9.0, 0.5))
            if role == "console":
                bodies = [runs.run_report(role, None, log, T0, end, agent=console._agent(kind))
                          for kind in ("owner", "event") for end in (None, T0 + 10)]
            else:
                n = len(self.rows())
                self.L._run_row(role, "missing-job", log, T0)
                self.L._run_row(role, "missing-job", log, T0, T0 + 10, True)
                bodies = self.rows()[n:]
                self.assertEqual(len(bodies), 2, role)
            for b in bodies:
                self.assertTrue(runs._AGENT.fullmatch(b.get("agent") or ""), (role, b))


class RealAgentKeptTest(Rows):
    """A run's later rows name the agent its start row named, also when the job is no longer in self.jobs."""

    def agents_of(self, jid):
        return [r.get("agent") for r in self.rows("builder") if r["job_id"] == jid]

    def test_adopted_run_that_ended_while_down(self):
        jid = self.approved(agent="ui-layout")
        self.launcher.add(self.handle("40-1.json", 401, 10 ** 6, 0, res(7, 1, 0, 0, 9.0, 0.5)))
        self.run_for(10)
        self.run_for(5, L=self.make())  # pid 401 is not alive: it ended while the listener was down
        self.assertEqual(self.agents_of(jid), ["ui-layout", "ui-layout"])

    def test_dropped_run_whose_job_is_gone(self):
        jid = self.approved(agent="ui-layout")
        self.launcher.add(self.handle("41-1.json", 402, 10 ** 6, 0, res(7, 1, 0, 0, 9.0, 0.5)))
        self.run_for(10)
        self.L.jobs.pop(jid, None)
        self.L._drop(jid, "job gone", T0 + 50)
        self.assertEqual(self.agents_of(jid), ["ui-layout", "ui-layout"])
