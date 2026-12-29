"""Which run is an owner run, with real processes: the listener starts a stand-in `claude` with the real launcher, and that
runs the real `opsctl pm` against a fake hub CLI. The prompt of a run is the shell script the stand-in runs."""
import os
import sys
import time
import unittest
from unittest import mock

from opsctl import proc
from tests.fakes import FakeHubCli
from tests.test_listener import Case, T0

LIMITS = {"memory_max_bytes": 2 ** 30, "cpu_quota_pct": 400, "slice_memory_max_bytes": 2 ** 33, "slice_cpu_quota_pct": 600,
          "check_jobs": 1}
BOARD = "general-personal"
JOB = {"id": "j1", "lane": "personal", "repo": "me/app", "title": "Fix", "state": "building", "board_id": BOARD,
       "project_id": None, "idempotency_key": None}
CANCEL = "opsctl pm cancel --job j1 --why x"
AS_OWNER = "OPSCTL_PM_EVENT=message:1 "


class RunCase(Case):
    limits = None

    def setUp(self):
        super().setUp()
        self.fake = FakeHubCli(self.tmp.name)
        self.fake.respond("GET", "/jobs/j1", (200, JOB))
        self.fake.respond("GET", "/boards/%s/chat" % BOARD, (200, {
            "messages": [{"seq": 1, "kind": "message", "text": "Stop it"}], "memory": [], "results": []}))
        # claude takes longer to start than the listener to save its record; the stand-in waits for that, 5 s at most
        self.script("claude", 'n=0; until grep -qs "\\"pid\\": $$" "$OPSCTL_STATE_DIR/state.json" || [ $n = 100 ]; do\n'
                              '  n=$((n + 1)); sleep 0.05; done\nsh -s\necho "rc=$?"\nexit 0\n')
        self.script("systemctl", "exit 0\n")  # the launcher caps the slice of the real agents with it
        hub = self.script("hub", 'FAKE_HUB_DIR="%s" exec "%s" "$@"\n' % (self.fake.dir, self.fake.path))
        self.work = os.path.join(self.tmp.name, "work")
        os.mkdir(self.work)
        keep = {k: v for k, v in os.environ.items() if k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS")}
        path = os.pathsep.join([self.fake.bin, os.path.dirname(sys.executable), os.environ["PATH"]])
        self.real = dict(launcher=proc.ProcLauncher(os.path.join(self.tmp.name, "logs"), limits=self.limits, log=lambda m: None),
                         pid_alive=proc.is_ours, prepare=lambda job, role: (self.work, {}),
                         env=dict(keep, PATH=path, HOME=self.tmp.name, OPS_HUB_CLI=hub))
        self.L = self.make(**self.real)

    def script(self, name, body):
        path = os.path.join(self.fake.bin, name)
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + body)
        os.chmod(path, 0o700)
        return path

    def start(self, event, script):
        h = self.L._launch_aux("j1", "pm", JOB, T0, "pm:" + event, script)
        self.assertIsNotNone(h)
        self.addCleanup(lambda: (h.kill(), h.popen.wait()))
        return h

    def end(self, h):
        """What the run printed, its last line the exit code of its script."""
        h.popen.wait(timeout=60)
        with open(h.out_path) as f:
            return f.read()

    def writes(self):
        return [c[2] for c in self.fake.calls() if c[1] != "GET"]

    def assert_cancelled(self, out):
        self.assertTrue(out.endswith("rc=0\n"), out)
        self.assertEqual(self.writes(), ["/jobs/j1/cancel", "/boards/%s/log" % BOARD])

    def assert_refused(self, out):
        self.assertIn("refused", out)
        self.assertTrue(out.endswith("rc=2\n"), out)
        self.assertEqual(self.writes(), [])


class IdentityTest(RunCase):
    def test_a_run_for_an_owner_message_cancels_a_persons_job(self):
        self.assert_cancelled(self.end(self.start("message:1", CANCEL)))

    def test_an_event_run_does_not(self):
        self.assert_refused(self.end(self.start("failed:x", CANCEL)))

    def test_an_event_run_that_names_an_owner_message_does_not(self):
        for script in (AS_OWNER + CANCEL, "export %s; %s" % (AS_OWNER, CANCEL), "env %s sh -c '%s; exit $?'" % (AS_OWNER, CANCEL)):
            with self.subTest(script=script):
                self.L.aux.clear()
                self.assert_refused(self.end(self.start("failed:x", script)))

    def test_a_state_file_of_its_own_does_not_help(self):
        """The copy names the real process and session, with an owner message as the event."""
        copy = ('mkdir own; sed "s/pm:failed:x/pm:message:1/" "$OPSCTL_STATE_DIR/state.json" > own/state.json; '
                'grep -q pm:message:1 own/state.json || exit 9; ')
        moved = "OPSCTL_STATE_DIR=$PWD/own "
        for script in (moved + AS_OWNER + CANCEL, "env %s %s sh -c '%s; exit $?'" % (moved, AS_OWNER, CANCEL)):
            with self.subTest(script=script):
                self.L.aux.clear()
                self.assert_refused(self.end(self.start("failed:x", "rm -rf own; " + copy + script)))

    def test_a_run_that_outlives_the_listener_stays_an_owner_run(self):
        h = self.start("message:1", "until [ -e go ]; do sleep 0.05; done; " + CANCEL)
        self.until_claude(h)
        self.L = self.make(**self.real)
        self.L._adopt(T0 + 5)
        self.L._save(T0 + 5)
        self.assertEqual([a["pid"] for a in self.L.aux.values()], [h.pid])
        open(os.path.join(self.work, "go"), "w").close()
        self.assert_cancelled(self.end(h))

    def until_claude(self, h):
        sid = self.L.aux["j1:pm"]["session_id"]
        for _ in range(200):
            if proc.is_ours(h.pid, sid):
                return
            time.sleep(0.05)
        self.fail("the run is not a claude process")


class ScopedTest(RunCase):
    """The same under the launcher's systemd scope, as on a device with memory limits."""
    limits = LIMITS

    def setUp(self):
        without_slice = [a for a in proc.SCOPE if not a.startswith("--slice")]  # not in the slice of the real agents
        patch = mock.patch.object(proc, "SCOPE", without_slice)
        patch.start()
        self.addCleanup(patch.stop)
        super().setUp()

    def test_owner_and_event_runs_in_a_scope(self):
        out = self.end(self.start("failed:x", AS_OWNER + CANCEL))
        if not self.L.launcher.scoped:
            self.skipTest("systemd-run --user does not work here")
        self.assert_refused(out)
        self.L.aux.clear()
        self.assert_cancelled(self.end(self.start("message:1", CANCEL)))


del Case

if __name__ == "__main__":
    unittest.main()
