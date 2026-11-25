import os
import unittest

from opsctl import daemon as daemonmod
from opsctl import run as runmod
from opsctl import state
from opsctl.hub import LeaseLost, Unreachable
from tests.fakes import FakeHandle, FakeLauncher, Recorder, make_kit, tmpdir, write_record

PR = "https://github.com/me/app/pull/3"
SIDS = ["123e4567-e89b-12d3-a456-4266141740%02d" % i for i in range(10, 40)]
JOB = {"id": "j9", "repo": "me/app", "path": "", "title": "Queue smoke", "prompt": "add docs/queue-smoke.md",
       "questions": []}


class DaemonHub:
    """In-process hub double with the CliHub method names."""

    def __init__(self):
        self.calls = []
        self.jobs = []
        self.lost = False
        self.down = False
        self.questions = []

    def _log(self, *c):
        self.calls.append(c)

    def claim(self):
        self._log("claim")
        if self.down:
            raise Unreachable("down")
        return self.jobs.pop(0) if self.jobs else None

    def renew(self, job_id):
        self._log("renew", job_id)
        if self.lost:
            raise LeaseLost("lost")
        return dict(JOB, id=job_id, questions=[dict(q) for q in self.questions])

    def heartbeat(self, running_jobs, disk_free_gb):
        self._log("heartbeat", running_jobs, disk_free_gb)
        return True

    def report(self, job_id, note, state=None):
        self._log("report", job_id, note, state)
        return True

    def ask(self, job_id, text):
        self._log("ask", job_id, text)
        self.questions.append({"id": "q%d" % (len(self.questions) + 1), "text": text, "answer": None})
        return True

    def complete(self, job_id, result, pr_url=None, note=None):
        self._log("complete", job_id, result, pr_url, note)
        return True

    def flush(self):
        return 0

    def names(self, name):
        return [c for c in self.calls if c[0] == name]


class DaemonCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.kit, self.runs = make_kit(self.tmp.name)
        self.project = os.path.join(self.kit, "projects", "app")
        self.state_dir = os.path.join(self.tmp.name, "state")
        self.hub = DaemonHub()
        self.la = FakeLauncher()
        self.sh = Recorder()
        self.killpg = Recorder()
        self.alive = set()
        self.sids = iter(SIDS)

    def tearDown(self):
        self.tmp.cleanup()

    def make_run(self, job):
        return runmod.Run(job, kit_root=self.kit, runs_dir=self.runs, launcher=self.la, hub=self.hub, env={},
                          sh=self.sh, killpg=self.killpg, pid_alive=lambda p: p in self.alive, grace=600,
                          new_sid=lambda: next(self.sids))

    def daemon(self):
        return daemonmod.Daemon(self.hub, self.make_run, self.state_dir, disk_free=lambda: 42.5)

    def run_for(self, d, start, end, step=1):
        t = start
        while t <= end:
            d.tick(t)
            t += step
        return t


class IdleTest(DaemonCase):
    def test_AC_8_1_idle_claims_every_30s_and_beats_every_60s(self):
        d = self.daemon()
        self.run_for(d, 0, 90)
        self.assertEqual(len(self.hub.names("claim")), 4)  # 0, 30, 60, 90
        beats = self.hub.names("heartbeat")
        self.assertEqual(len(beats), 2)  # 0, 60
        self.assertEqual(beats[0][1:], (0, 42.5))
        self.assertIsNotNone(state.load(self.state_dir).get("last_heartbeat_at"))

    def test_AC_8_1_unreachable_hub_keeps_polling(self):
        self.hub.down = True
        d = self.daemon()
        self.run_for(d, 0, 61)
        self.assertEqual(len(self.hub.names("claim")), 3)


class JobTest(DaemonCase):
    def test_AC_8_2_claimed_job_starts_controller_and_renews_every_60s(self):
        self.hub.jobs.append(dict(JOB))
        self.la.add(FakeHandle("working", SIDS[0], ticks=10000))
        d = self.daemon()
        self.run_for(d, 0, 150)
        self.assertEqual(len(self.la.launched), 1)
        self.assertEqual(self.la.launched[0][0].stdin, JOB["prompt"])
        self.assertIn(("report", "j9", "controller started", "running"), self.hub.calls)
        renews = [i for i, c in enumerate(self.hub.calls) if c[0] == "renew"]
        self.assertEqual(len(renews), 3)  # 0, 60, 120
        self.assertIn(("heartbeat", 1, 42.5), self.hub.calls)
        self.assertEqual(len(self.hub.names("claim")), 1, "a busy daemon must not claim")
        self.assertEqual(state.load(self.state_dir)["run"]["job"]["id"], "j9")

    def test_AC_8_3_lease_lost_stops_run_and_polls_again(self):
        self.hub.jobs.append(dict(JOB))
        self.la.add(FakeHandle("working", SIDS[0], ticks=10000))
        d = self.daemon()
        self.run_for(d, 0, 5)
        run = d.run
        write_record(self.runs, "p1", controller=run.controller_name, state="executing",
                     autostart_claude_pid="555", autostart_worktree=self.project)
        self.alive.add(555)
        self.hub.lost = True
        self.run_for(d, 6, 61)
        self.assertIsNone(d.run)
        stop = [os.path.join(self.kit, "agent-kit.sh"), "stop", self.project, "p1"]
        self.assertIn(stop, [list(c[0]) for c in self.sh.calls])
        self.assertIn(555, [c[0] for c in self.killpg.calls])
        claims_before = len(self.hub.names("claim"))
        self.run_for(d, 62, 95)
        self.assertGreater(len(self.hub.names("claim")), claims_before)
        self.assertEqual(self.hub.names("complete"), [])

    def test_AC_8_3_job_gone_404_stops_run(self):
        from opsctl.hub import HubError
        self.hub.jobs.append(dict(JOB))
        self.la.add(FakeHandle("working", SIDS[0], ticks=10000))
        d = self.daemon()
        self.run_for(d, 0, 5)

        def gone(job_id):
            self.hub.calls.append(("renew", job_id))
            raise HubError("not found", 404, {"error": "not found"})
        self.hub.renew = gone
        self.run_for(d, 6, 61)
        self.assertIsNone(d.run)
        self.assertTrue(self.la.launched and True)

    def test_AC_8_4_killed_controller_means_no_more_renews(self):
        self.hub.jobs.append(dict(JOB))
        self.la.add(FakeHandle("spawned", SIDS[0]))
        d = self.daemon()
        self.run_for(d, 0, 2)
        write_record(self.runs, "p1", controller=d.run.controller_name, state="executing",
                     autostart_claude_pid="556", autostart_worktree=self.project)
        self.alive.add(556)
        with open(os.path.join(self.runs, "p1.questions.md"), "w") as f:
            f.write("- 2026-11-25T00:00:00Z sup p1 Q 1 x? => y\n")
        self.la.add(FakeHandle("", None, rc=-9, ticks=67))
        self.run_for(d, 3, 200)
        stop = [os.path.join(self.kit, "agent-kit.sh"), "stop", self.project, "p1"]
        self.assertIn(stop, [list(c[0]) for c in self.sh.calls])
        self.assertIn(556, [c[0] for c in self.killpg.calls])
        renew_times = [c for c in self.hub.names("renew")]
        self.assertEqual(len(renew_times), 2)  # at 0 and 60; the kill is seen at ~70, then none
        self.assertIsNone(d.run)
        self.assertEqual(self.hub.names("complete"), [])
        self.assertGreaterEqual(len(self.hub.names("claim")), 2)

    def test_AC_8_5_ask_answer_from_renew_fed_once(self):
        self.hub.jobs.append(dict(JOB))
        self.la.add(FakeHandle("OPSCTL ASK Which sentence?", SIDS[0]))
        d = self.daemon()
        self.run_for(d, 0, 5)
        self.assertIn(("ask", "j9", "Which sentence?"), self.hub.calls)
        self.run_for(d, 6, 70)
        self.assertEqual(len(self.la.launched), 1, "no answer yet, no resume")
        self.hub.questions[0]["answer"] = "Hello from the queue."
        self.la.add(FakeHandle("writing", SIDS[0], ticks=100))
        self.run_for(d, 71, 200)
        self.assertEqual(len(self.la.launched), 2)
        self.assertIn("Hello from the queue.", self.la.launched[1][0].stdin)
        self.assertEqual(self.la.launched[1][0].argv[:4], ["claude", "-p", "--resume", SIDS[0]])
        self.assertIn("q1", state.load(self.state_dir)["run"]["fed_answers"])

    def test_AC_8_6_done_completes_with_pr_then_polls(self):
        self.hub.jobs.append(dict(JOB))
        self.la.add(FakeHandle("OPSCTL DONE " + PR, SIDS[0], ticks=3))
        d = self.daemon()
        self.run_for(d, 0, 40)
        self.assertEqual(self.hub.names("complete"), [("complete", "j9", "done", PR, None)])
        self.assertIsNone(d.run)
        self.assertGreaterEqual(len(self.hub.names("claim")), 2)
        self.assertIsNone(state.load(self.state_dir).get("run"))

    def test_AC_8_6_failed_completes_with_note(self):
        self.hub.jobs.append(dict(JOB))
        self.la.add(FakeHandle("OPSCTL FAILED no such file", SIDS[0]))
        d = self.daemon()
        self.run_for(d, 0, 5)
        # step 1 of opsctl-safeguards (AC-1.1): the note names the attempt and the device
        done = self.hub.names("complete")
        self.assertEqual([c[:4] for c in done], [("complete", "j9", "failed", None)])
        self.assertRegex(done[0][4], r"^attempt 1 failed on [^:]+: no such file")


class LockTest(DaemonCase):
    def test_AC_8_7_one_daemon_per_state_dir(self):
        a = daemonmod.acquire_lock(self.state_dir)
        self.assertIsNotNone(a)
        import subprocess
        import sys
        code = "from opsctl import daemon; import sys; sys.exit(0 if daemon.acquire_lock(sys.argv[1]) is None else 1)"
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        p = subprocess.run([sys.executable, "-c", code, self.state_dir], cwd=root)
        self.assertEqual(p.returncode, 0, "a second daemon got the lock")
        a.close()


class LeftoverTest(DaemonCase):
    def test_AC_8_7_leftover_controller_process_is_killed(self):
        self.hub.jobs.append(dict(JOB))
        self.la.add(FakeHandle("working", SIDS[0], ticks=10000, pid=31337))
        d = self.daemon()
        self.run_for(d, 0, 2)
        self.assertEqual(state.load(self.state_dir)["run"]["controller_pid"], 31337)
        # opsctl dies here (SIGKILL): a new daemon starts from the same state file
        self.alive.add(31337)
        d2 = self.daemon()
        d2.tick(100)
        self.assertIn(31337, [c[0] for c in self.killpg.calls])

    def test_AC_8_7_leftover_resumed_builder_is_killed(self):
        self.hub.jobs.append(dict(JOB))
        self.la.add(FakeHandle("working", SIDS[0], ticks=10000, pid=31337))
        d = self.daemon()
        self.run_for(d, 0, 2)
        write_record(self.runs, "p1", controller=d.run.controller_name, state="asking", autostart_session_id=SIDS[7],
                     autostart_worktree=self.project, tier="opus")
        with open(os.path.join(self.runs, "p1.inbox.md"), "a") as f:
            f.write("- 2026-11-25T00:00:01Z ctl p1 A 1 README\n")
        self.la.add(FakeHandle("builder carried on", SIDS[7], ticks=10000, pid=4747))
        self.run_for(d, 3, 6)
        self.assertEqual(self.la.launched[-1][0].argv[:4], ["claude", "-p", "--resume", SIDS[7]])
        # opsctl dies here (SIGKILL): a new daemon starts from the same state file
        self.alive.update({31337, 4747})
        d2 = self.daemon()
        d2.tick(100)
        self.assertIn(4747, [c[0] for c in self.killpg.calls])

    def test_AC_8_7_corrupt_leftover_pids_do_not_crash_the_stop(self):
        name = runmod.controller_name_for("old2")
        state.save(self.state_dir, {"run": {"job": {"id": "old2", "repo": "me/app", "path": "", "title": "t"},
                                            "controller_name": name, "project": self.project, "subpath": "",
                                            "session_id": SIDS[6], "outcome": None, "controller_pid": 10 ** 10,
                                            "builder_pids": {"a": [10 ** 12, SIDS[8]], "b": "junk", "c": [7]}}})
        write_record(self.runs, "p8", controller=name, state="executing", autostart_claude_pid="998",
                     autostart_worktree=self.project)
        self.alive.add(998)
        d = daemonmod.Daemon(self.hub, lambda job: runmod.Run(job, kit_root=self.kit, runs_dir=self.runs,
                                                               launcher=self.la, hub=self.hub, env={}, sh=self.sh,
                                                               killpg=self.killpg, grace=600,
                                                               new_sid=lambda: next(self.sids)),
                             self.state_dir, disk_free=lambda: 42.5)
        d.tick(0)  # real pid checks: the huge pids must be refused, not crash the stop
        stop = [os.path.join(self.kit, "agent-kit.sh"), "stop", self.project, "p8"]
        self.assertIn(stop, [list(c[0]) for c in self.sh.calls])
        killed = [c[0] for c in self.killpg.calls]
        self.assertNotIn(10 ** 10, killed)
        self.assertNotIn(10 ** 12, killed)
        self.assertIsNone(state.load(self.state_dir).get("run"))
        self.assertEqual(len(self.hub.names("claim")), 1)

    def test_AC_8_7_leftover_run_is_stopped_before_first_claim(self):
        name = runmod.controller_name_for("old1")
        state.save(self.state_dir, {"run": {"job": {"id": "old1", "repo": "me/app", "path": "", "title": "t"},
                                            "controller_name": name, "project": self.project, "subpath": "",
                                            "session_id": SIDS[5], "outcome": None}})
        write_record(self.runs, "p9", controller=name, state="executing", autostart_claude_pid="999",
                     autostart_worktree=self.project)
        self.alive.add(999)
        d = self.daemon()
        d.tick(0)
        stop = [os.path.join(self.kit, "agent-kit.sh"), "stop", self.project, "p9"]
        self.assertEqual(list(self.sh.calls[0][0]), stop)
        self.assertIn(999, [c[0] for c in self.killpg.calls])
        self.assertEqual(self.hub.names("renew"), [])
        # step 1 of opsctl-safeguards (AC-1.4): the only call before the first heartbeat is the leftover's note
        before = [c for c in self.hub.calls[:self.hub.calls.index(("heartbeat", 0, 42.5))]]
        self.assertEqual([(c[0], c[1]) for c in before], [("report", "old1")])
        self.assertIsNone(state.load(self.state_dir).get("run"))
        self.assertEqual(len(self.hub.names("claim")), 1)


if __name__ == "__main__":
    unittest.main()
