"""How a command finds the process that started it (opsctl/proc.py, opsctl/state.py `pm_run`)."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from opsctl import pmcli, proc, state

SID = "11111111-1111-4111-8111-111111111111"


class AncestorsTest(unittest.TestCase):
    def test_nearest_first_up_to_the_first_process(self):
        up = list(proc.ancestors())
        self.assertEqual(up[0], os.getppid())
        self.assertEqual(len(up), len(set(up)))
        self.assertNotIn(os.getpid(), up)
        self.assertNotIn(0, up)

    def test_the_same_without_proc(self):
        real = open

        def no_proc(path, *a, **kw):
            if str(path).startswith("/proc/"):
                raise FileNotFoundError(path)
            return real(path, *a, **kw)
        with_proc = list(proc.ancestors())
        with mock.patch("builtins.open", no_proc):
            self.assertEqual(list(proc.ancestors()), with_proc)

    def test_a_process_that_is_gone_has_no_parent(self):
        self.assertEqual(proc._parent(proc.PID_MAX - 1), 0)


@unittest.skipUnless(os.path.isdir("/proc/self"), "needs /proc")
class StartEnvTest(unittest.TestCase):
    def test_it_is_the_environment_the_process_was_started_with(self):
        p = subprocess.Popen([sys.executable, "-c", "import os, sys; os.environ['A'] = 'changed'; print(flush=True); sys.stdin.read()"],
                             env={"A": "x=1", "B": ""}, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(p.communicate)
        p.stdout.readline()
        got = proc.start_env(p.pid)
        self.assertEqual((got["A"], got["B"]), ("x=1", ""))

    def test_one_that_cannot_be_read_is_empty(self):
        self.assertEqual(proc.start_env(proc.PID_MAX - 1), {})


class PmRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        claude = os.path.join(self.tmp.name, "claude")
        with open(claude, "w") as f:
            f.write("#!/bin/sh\necho up\nread x\n")
        os.chmod(claude, 0o700)
        self.p = subprocess.Popen([claude, "--session-id", SID], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(self.p.communicate)
        self.p.stdout.readline()
        self.a = {"role": "pm", "pid": self.p.pid, "session_id": SID, "key": "pm:message:1"}

    def found(self, *records):
        state.save(self.tmp.name, {"listener": {"aux": {"j%d:pm" % i: a for i, a in enumerate(records)}}})
        return state.pm_run(self.tmp.name, self.p.pid)

    def test_the_record_of_that_live_process(self):
        self.assertEqual(self.found("broken", dict(self.a, pid=1), self.a), self.a)

    def test_no_record_for_another_role_session_or_pid(self):
        for other in (dict(self.a, role="devops"), dict(self.a, session_id="22222222-2222-4222-8222-222222222222"),
                      dict(self.a, session_id=None), dict(self.a, pid=os.getpid())):
            with self.subTest(other=other):
                self.assertIsNone(self.found(other))

    def test_without_proc_the_state_dir_of_the_environment_is_read(self):
        self.found(self.a)
        with mock.patch.object(proc, "start_env", lambda pid: None), \
                mock.patch.object(proc, "ancestors", lambda: iter([os.getpid(), self.p.pid, 1])):
            self.assertEqual(pmcli._started_run({"OPSCTL_STATE_DIR": self.tmp.name}), self.a)
            self.found(dict(self.a, pid=1))
            self.assertIsNone(pmcli._started_run({"OPSCTL_STATE_DIR": self.tmp.name}))

    def test_no_record_in_a_broken_or_missing_file(self):
        for d in ({}, {"listener": None}, {"listener": {"aux": []}}):
            state.save(self.tmp.name, d)
            self.assertIsNone(state.pm_run(self.tmp.name, self.p.pid))
        self.assertIsNone(state.pm_run(os.path.join(self.tmp.name, "none"), self.p.pid))


if __name__ == "__main__":
    unittest.main()
