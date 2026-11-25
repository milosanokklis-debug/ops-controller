"""Step 1: a clear failure note on every failed attempt."""
import os

from opsctl import daemon as daemonmod
from opsctl import state

try:
    from opsctl import notes
except ImportError:  # red: the module does not exist yet
    notes = None
from opsctl.hub import HubError, LeaseLost
from tests.fakes import FakeHandle, write_record
from tests.test_daemon import JOB, SIDS, DaemonCase

DEV = "opsctl-testbox"


class LoggedHandle(FakeHandle):
    def __init__(self, *a, out_path=None, **k):
        super().__init__(*a, **k)
        self.out_path = out_path


class NotesCase(DaemonCase):
    def daemon(self):
        d = daemonmod.Daemon(self.hub, self.make_run, self.state_dir, disk_free=lambda: 42.5)
        d.device = DEV
        return d

    def reports(self):
        return [c for c in self.hub.calls if c[0] == "report" and c[2] != "controller started"]


class FailedTest(NotesCase):
    def test_AC_1_1_failed_run_complete_note_names_attempt_device_reason_log(self):
        self.hub.jobs.append(dict(JOB, attempts=1))
        self.la.add(LoggedHandle("OPSCTL FAILED tests do not pass", SIDS[0], out_path="/var/log/x/1-1.json"))
        d = self.daemon()
        self.run_for(d, 0, 5)
        done = self.hub.names("complete")
        self.assertEqual(len(done), 1)
        _, jid, result, pr, note = done[0]
        self.assertEqual(result, "failed")
        self.assertTrue(note.startswith("attempt 2 failed on %s:" % DEV), note)
        self.assertIn("tests do not pass", note)
        self.assertIn("/var/log/x/1-1.json", note)

    def test_AC_1_1_start_error_note(self):
        self.hub.jobs.append(dict(JOB, repo="me/unknown-repo"))
        d = self.daemon()
        self.run_for(d, 0, 2)
        _, _, result, _, note = self.hub.names("complete")[0]
        self.assertEqual(result, "failed")
        self.assertTrue(note.startswith("attempt 1 failed on %s:" % DEV), note)


class DeadTest(NotesCase):
    def test_AC_1_2_killed_controller_reports_note_and_never_completes(self):
        self.hub.jobs.append(dict(JOB, attempts=0))
        self.la.add(FakeHandle("", None, rc=-9))
        d = self.daemon()
        self.run_for(d, 0, 5)
        self.assertEqual(self.hub.names("complete"), [])
        rs = self.reports()
        self.assertEqual(len(rs), 1, self.hub.calls)
        self.assertTrue(rs[0][2].startswith("attempt 1 failed on %s: controller killed" % DEV), rs[0][2])


class RenewTest(NotesCase):
    def _start(self):
        self.hub.jobs.append(dict(JOB))
        self.la.add(FakeHandle("working", SIDS[0], ticks=10000))
        d = self.daemon()
        self.run_for(d, 0, 5)
        return d

    def test_AC_1_3_lease_lost_note(self):
        d = self._start()
        self.hub.lost = True
        self.run_for(d, 6, 61)
        rs = self.reports()
        self.assertEqual(len(rs), 1, self.hub.calls)
        self.assertIn("lease lost", rs[0][2])
        self.assertIn(DEV, rs[0][2])

    def test_AC_1_3_job_gone_note_and_refusal_does_not_raise(self):
        d = self._start()

        def gone(job_id):
            raise HubError("not found", 404, {"error": "not found"})

        def refuse(job_id, note, state=None):
            self.hub.calls.append(("report", job_id, note, state))
            return False
        self.hub.renew = gone
        self.hub.report = refuse
        self.run_for(d, 6, 61)
        rs = self.reports()
        self.assertEqual(len(rs), 1, self.hub.calls)
        self.assertIn("404", rs[0][2])
        self.assertIsNone(d.run)


class AbandonTest(NotesCase):
    def test_AC_1_4_leftover_run_gets_restart_note(self):
        state.update(self.state_dir, run={"job": {"id": "j7", "repo": "me/app", "path": "", "title": "t"},
                                          "controller_name": "opsctl-j7-abcdef12"})
        d = self.daemon()
        self.run_for(d, 0, 0)
        rs = self.reports()
        self.assertEqual(len(rs), 1, self.hub.calls)
        self.assertEqual(rs[0][1], "j7")
        self.assertTrue(rs[0][2].startswith("attempt abandoned: opsctl restarted on %s" % DEV), rs[0][2])

    def test_AC_1_5_shutdown_during_run_gets_stopped_note(self):
        self.hub.jobs.append(dict(JOB))
        self.la.add(FakeHandle("working", SIDS[0], ticks=10000))
        d = self.daemon()
        self.run_for(d, 0, 3)
        d.shutdown("opsctl stopped")
        rs = self.reports()
        self.assertEqual(len(rs), 1, self.hub.calls)
        self.assertTrue(rs[0][2].startswith("attempt abandoned: opsctl stopped on %s" % DEV), rs[0][2])

    def test_AC_1_5_idle_shutdown_sends_nothing(self):
        d = self.daemon()
        self.run_for(d, 0, 3)
        d.shutdown("opsctl stopped")
        self.assertEqual(self.reports(), [])


class FormatTest(NotesCase):
    def test_AC_1_6_one_line_capped_and_redacted(self):
        self.assertIsNotNone(notes, "opsctl.notes is missing")
        secret = "ghp_" + "A" * 36
        pat = "github_pat_" + "B" * 60
        oat = "sk-ant-oat01-" + "c" * 80
        n = notes.failure(3, DEV, "boom\nline two %s %s %s " % (secret, pat, oat) + "x" * 900, log="/l/1.json")
        self.assertNotIn("\n", n)
        self.assertLessEqual(len(n), 500)
        for s in (secret, pat, oat):
            self.assertNotIn(s, n)
        self.assertIn("[redacted]", n)
        self.assertTrue(n.startswith("attempt 3 failed on %s: boom line two" % DEV))

    def test_AC_1_6_daemon_note_is_redacted(self):
        secret = "gho_" + "Z" * 36
        self.hub.jobs.append(dict(JOB))
        self.la.add(FakeHandle("OPSCTL FAILED push refused with token %s" % secret, SIDS[0]))
        d = self.daemon()
        self.run_for(d, 0, 5)
        note = self.hub.names("complete")[0][4]
        self.assertNotIn(secret, note)
        self.assertLessEqual(len(note), 500)
