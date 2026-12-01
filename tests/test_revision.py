"""opsctl/revision.py: the listener records the code it runs; stale() says whether a running listener has older code
than HEAD. Commands go through a fake run; nothing real is touched."""
import io
import json
import os
import stat
import subprocess
import unittest

from opsctl import revision
from tests.fakes import tmpdir

HEAD, OLD = "2" * 40, "1" * 40
UNIT = "opsctl-listen.service"


class FakeRun:
    """Answers git rev-parse and systemctl --user is-active / show from attributes; None = the command fails."""

    def __init__(self, active=True, pid="4242", mono="", sha=HEAD):
        self.active, self.pid, self.mono, self.sha = active, pid, mono, sha

    def __call__(self, argv, **kw):
        out = None
        if argv[:1] == ["git"] and "rev-parse" in argv:
            out = self.sha
        elif argv[:3] == ["systemctl", "--user", "is-active"]:
            out = "active" if self.active else None
        elif argv[:5] == ["systemctl", "--user", "show", "-p", "MainPID"]:
            out = self.pid
        elif argv[:5] == ["systemctl", "--user", "show", "-p", "ActiveEnterTimestampMonotonic"]:
            out = self.mono
        return subprocess.CompletedProcess(argv, 1 if out is None else 0, (out or "") + "\n", "")


class Clock:
    def __init__(self, t, mono):
        self.t, self.mono = t, mono

    def time(self):
        return self.t

    def monotonic(self):
        return self.mono


# now = 10_000 s wall, 1_000 s monotonic: the monotonic clock started at wall 9_000
CLOCK = Clock(10000.0, 1000.0)


class RecordTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.sd = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_writes_head_pid_here_0600(self):
        revision.record(self.sd, "/co", 77, 1795640000, FakeRun(sha=HEAD))
        p = os.path.join(self.sd, "listener-rev.json")
        with open(p) as f:
            d = json.load(f)
        self.assertEqual((d["pid"], d["sha"], d["here"]), (77, HEAD, "/co"))
        self.assertEqual(d["started_at"], "2026-11-25T20:53:20Z")
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)

    def test_record_in_a_non_git_dir_writes_null_sha(self):
        revision.record(self.sd, self.sd, 77, 0, FakeRun(sha=None))
        with open(os.path.join(self.sd, "listener-rev.json")) as f:
            self.assertIsNone(json.load(f)["sha"])

    def test_record_with_real_git_on_a_plain_dir_does_not_raise(self):
        revision.record(self.sd, self.sd, 77, 0, subprocess.run)
        with open(os.path.join(self.sd, "listener-rev.json")) as f:
            self.assertIsNone(json.load(f)["sha"])


class StaleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.sd = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def rec(self, pid, sha):
        revision.record(self.sd, "/co", pid, 0, FakeRun(sha=sha))

    def stale(self, run, head_time=9500):
        return revision.stale(self.sd, HEAD, head_time, run, CLOCK)

    def test_not_active_is_never_stale(self):
        self.rec(4242, OLD)
        self.assertFalse(self.stale(FakeRun(active=False))[0])

    def test_record_of_the_running_pid_with_an_older_sha_is_stale(self):
        self.rec(4242, OLD)
        st, why = self.stale(FakeRun())
        self.assertTrue(st)
        self.assertIn(OLD[:12], why)

    def test_record_of_the_running_pid_at_head_is_not_stale(self):
        self.rec(4242, HEAD)
        self.assertFalse(self.stale(FakeRun(mono="1"))[0])  # the record wins over the start time

    def test_no_record_and_started_before_the_head_commit_is_stale(self):
        # started at monotonic 100 s = wall 9_100, HEAD committed at 9_500
        self.assertTrue(self.stale(FakeRun(mono=str(100 * 10 ** 6)))[0])

    def test_record_of_another_pid_falls_back_to_the_start_time(self):
        self.rec(1, HEAD)
        self.assertTrue(self.stale(FakeRun(mono=str(100 * 10 ** 6)))[0])
        # started at monotonic 900 s = wall 9_900, after the HEAD commit
        self.assertFalse(self.stale(FakeRun(mono=str(900 * 10 ** 6)))[0])

    def test_unknown_start_time_is_never_stale(self):
        for mono in ("", "0", "n/a", None):
            self.assertEqual(self.stale(FakeRun(mono=mono)), (False, "unknown"), mono)

    def test_unknown_head_time_is_never_stale(self):
        self.assertEqual(self.stale(FakeRun(mono="1"), head_time=None), (False, "unknown"))

    def test_failing_mainpid_probe_falls_back_to_the_start_time(self):
        self.rec(4242, OLD)
        self.assertEqual(self.stale(FakeRun(pid=None)), (False, "unknown"))

    def test_garbage_record_is_ignored(self):
        with open(os.path.join(self.sd, "listener-rev.json"), "w") as f:
            f.write("[not json")
        self.assertEqual(self.stale(FakeRun()), (False, "unknown"))


class ListenerRecordsTest(unittest.TestCase):
    def test_listener_main_records_its_revision_after_the_lock(self):
        from unittest import mock
        from opsctl import config, listener, settings

        class Stop(Exception):
            pass
        with tmpdir() as t:
            env = {"HOME": t, "PATH": os.environ["PATH"], "OPSCTL_STATE_DIR": os.path.join(t, "st")}
            settings.save(env, lane="personal")
            with mock.patch("opsctl.state.acquire_lock", return_value=object()), \
                    mock.patch("opsctl.hub.CliHub", side_effect=Stop):
                with self.assertRaises(Stop):
                    listener.main(env=env, out=io.StringIO())
            with open(os.path.join(t, "st", "listener-rev.json")) as f:
                d = json.load(f)
        self.assertEqual((d["pid"], d["here"]), (os.getpid(), config.HERE))
        self.assertEqual(d["sha"], subprocess.run(["git", "-C", config.HERE, "rev-parse", "HEAD"],
                                                  capture_output=True, text=True).stdout.strip())


if __name__ == "__main__":
    unittest.main()
