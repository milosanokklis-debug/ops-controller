"""Step 3: usage-limit detection from what Claude Code reports locally, and the hub usage flag."""
import contextlib
import io
import json
import os
import unittest
from unittest import mock

from opsctl import cli, kit, state
from opsctl import run as runmod
from opsctl.proc import ProcHandle
from tests.fakes import FakeHandle, tmpdir
from tests.test_daemon import JOB, SIDS, DaemonCase, DaemonHub

try:
    from opsctl import usage
except ImportError:  # red: the module does not exist yet
    usage = None

NOW = 1795640000
RESET_5H = NOW + 3 * 3600
RESET_7D = NOW + 4 * 86400


def event(u5=0.17, u7=0.23, status="allowed", s5="allowed", r5=RESET_5H, r7=RESET_7D):
    """A rate_limit_event line as claude -p --output-format stream-json --verbose prints it (captured live
    2026-11-25 with claude 2.1.328; utilization values changed per test)."""
    return {"type": "rate_limit_event",
            "rate_limit_info": {"status": status, "resetsAt": r5, "rateLimitType": "five_hour",
                                "overageStatus": "rejected", "overageDisabledReason": "org_level_disabled",
                                "isUsingOverage": False,
                                "unifiedWindows": {"five_hour": {"utilization": u5, "resetsAt": r5, "status": s5},
                                                   "seven_day": {"utilization": u7, "resetsAt": r7,
                                                                 "status": "allowed"}}},
            "uuid": "77375508-6cdc-4bd0-9068-9fdbc0a55907", "session_id": SIDS[0]}


RESULT = {"type": "result", "subtype": "success", "is_error": False, "result": "ok", "session_id": SIDS[0]}


def write_log(path, *objs):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        for o in objs:
            f.write((o if isinstance(o, str) else json.dumps(o)) + "\n")


class UsageCase(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(usage, "opsctl.usage is missing")
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.sd = os.path.join(self.tmp.name, "state")
        self.logs = os.path.join(self.sd, "logs")
        self.u = usage.Usage(self.sd, logs_dir=self.logs)

    def log(self, name, *objs, mtime=None):
        p = os.path.join(self.logs, name)
        write_log(p, *objs)
        if mtime is not None:
            os.utime(p, (mtime, mtime))
        return p


class EventTest(UsageCase):
    def test_AC_3_1_five_hour_over_threshold_is_near_until_its_reset(self):
        self.log("1-1.json", event(u5=0.93), RESULT)
        self.u.scan(NOW)
        st = self.u.current(NOW, threshold=90)
        self.assertEqual(st["state"], "near_limit")
        self.assertEqual(st["until"], RESET_5H)
        self.assertEqual(self.u.current(RESET_5H + 1, threshold=90)["state"], "ok")

    def test_AC_3_1_under_threshold_is_ok(self):
        self.log("1-1.json", event(u5=0.17), RESULT)
        self.u.scan(NOW)
        self.assertEqual(self.u.current(NOW, threshold=90)["state"], "ok")

    def test_AC_3_1_threshold_is_a_setting(self):
        self.log("1-1.json", event(u5=0.85), RESULT)
        self.u.scan(NOW)
        self.assertEqual(self.u.current(NOW, threshold=90)["state"], "ok")
        self.assertEqual(self.u.current(NOW, threshold=80)["state"], "near_limit")

    def test_AC_3_1_weekly_window_counts_with_its_own_reset(self):
        self.log("1-1.json", event(u5=0.2, u7=0.95), RESULT)
        self.u.scan(NOW)
        st = self.u.current(NOW, threshold=90)
        self.assertEqual((st["state"], st["until"]), ("near_limit", RESET_7D))

    def test_AC_3_1_rejected_status_is_near_even_under_threshold(self):
        self.log("1-1.json", event(u5=0.5, status="rejected", s5="rejected"), RESULT)
        self.u.scan(NOW)
        st = self.u.current(NOW, threshold=90)
        self.assertEqual((st["state"], st["until"]), ("near_limit", RESET_5H))

    def test_AC_3_1_latest_log_wins(self):
        self.log("1-1.json", event(u5=0.95), RESULT, mtime=NOW - 100)
        self.log("1-2.json", event(u5=0.10), RESULT, mtime=NOW - 10)
        self.u.scan(NOW)
        self.assertEqual(self.u.current(NOW, threshold=90)["state"], "ok")


class StatuslineTest(UsageCase):
    def statusline(self, pct5, r5=RESET_5H, pct7=10, r7=RESET_7D):
        return {"session_id": SIDS[1], "rate_limits": {"five_hour": {"used_percentage": pct5, "resets_at": r5},
                                                       "seven_day": {"used_percentage": pct7, "resets_at": r7}}}

    def test_AC_3_2_statusline_snapshot_counts_like_an_event(self):
        self.u.record_statusline(self.statusline(95), NOW)
        st = self.u.current(NOW, threshold=90)
        self.assertEqual((st["state"], st["until"]), ("near_limit", RESET_5H))

    def test_AC_3_2_passed_reset_counts_as_nothing(self):
        self.u.record_statusline(self.statusline(99, r5=NOW - 5), NOW)
        self.assertEqual(self.u.current(NOW, threshold=90)["state"], "ok")

    def test_AC_3_2_usage_record_cli_reads_stdin_and_prints_a_line(self):
        env = {"OPSCTL_STATE_DIR": self.sd, "XDG_CONFIG_HOME": self.tmp.name, "PATH": "/nonexistent"}
        out = io.StringIO()
        stdin = io.StringIO(json.dumps(self.statusline(95, r5=4102444800, r7=4102444800)))
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out), \
                mock.patch("sys.stdin", stdin):
            rc = cli.main(["usage", "record"])
        self.assertEqual(rc, 0)
        self.assertIn("95", out.getvalue())
        self.assertEqual(usage.Usage(self.sd).current(NOW, threshold=90)["state"], "near_limit")


class ForceTest(UsageCase):
    def cli(self, *args):
        env = {"OPSCTL_STATE_DIR": self.sd, "XDG_CONFIG_HOME": self.tmp.name, "PATH": "/nonexistent"}
        out = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(out):
            rc = cli.main(["usage", *args])
        return rc, out.getvalue()

    def test_AC_3_3_forced_near_wins_until_it_expires(self):
        self.log("1-1.json", event(u5=0.1), RESULT)
        self.u.scan(NOW)
        self.u.force_near(NOW, minutes=5)
        st = self.u.current(NOW + 60, threshold=90)
        self.assertEqual((st["state"], st["until"]), ("near_limit", NOW + 300))
        self.assertEqual(self.u.current(NOW + 301, threshold=90)["state"], "ok")

    def test_AC_3_3_ok_clears_forced_and_stored_near(self):
        self.log("1-1.json", event(u5=0.99), RESULT)
        self.u.scan(NOW)
        self.u.force_near(NOW, minutes=30)
        self.u.clear(NOW)
        self.assertEqual(self.u.current(NOW + 1, threshold=90)["state"], "ok")

    def test_AC_3_3_cli_near_ok_and_show(self):
        rc, _ = self.cli("near", "--minutes", "5")
        self.assertEqual(rc, 0)
        u = usage.Usage(self.sd)
        import time
        self.assertEqual(u.current(time.time(), threshold=90)["state"], "near_limit")
        rc, out = self.cli()
        self.assertIn("near_limit", out)
        rc, _ = self.cli("ok")
        self.assertEqual(rc, 0)
        self.assertEqual(usage.Usage(self.sd).current(time.time(), threshold=90)["state"], "ok")


class FlagHub(DaemonHub):
    def __init__(self):
        super().__init__()
        self.flag_status = 200

    def set_usage(self, state_, ttl_min=None):
        self._log("usage", state_, ttl_min)
        return 200 <= self.flag_status < 300


class DaemonFlagTest(DaemonCase):
    def setUp(self):
        super().setUp()
        self.assertIsNotNone(usage, "opsctl.usage is missing")
        self.hub = FlagHub()
        self.u = usage.Usage(self.state_dir, logs_dir=os.path.join(self.state_dir, "logs"))

    def daemon(self):
        d = super().daemon()
        d.usage = self.u
        d.usage_threshold = 90
        return d

    def flags(self):
        return self.hub.names("usage")

    def test_AC_3_4_near_pauses_claims_sets_flag_and_ok_resumes(self):
        self.u.force_near(NOW, minutes=30)
        d = self.daemon()
        self.run_for(d, NOW, NOW + 600, step=30)
        self.assertEqual(self.hub.names("claim"), [], "no claim while near the limit")
        self.assertEqual(self.flags()[0], ("usage", "near_limit", 30))
        self.assertEqual(len(self.flags()), 1, "the flag is not re-sent while it is fresh")
        self.assertIn("usage", str(state.load(self.state_dir).get("usage")))
        self.run_for(d, NOW + 630, NOW + 1900, step=30)
        self.assertEqual(self.flags()[-1], ("usage", "ok", None))
        self.assertGreater(len(self.hub.names("claim")), 0, "claims resume after the reset")

    def test_AC_3_4_ttl_follows_the_reset_and_is_clamped(self):
        self.u.force_near(NOW, minutes=3 * 1440)
        d = self.daemon()
        self.run_for(d, NOW, NOW + 30, step=30)
        self.assertEqual(self.flags()[0], ("usage", "near_limit", 1440))

    def test_AC_3_4_flag_is_refreshed_before_it_expires(self):
        # a 3 h reading with the ttl capped at 60 min: the hub's flag must be re-sent before each one lapses
        self.u.force_near(NOW, minutes=3 * 60)
        d = self.daemon()
        d.usage_ttl_cap = 60
        self.run_for(d, NOW, NOW + 3 * 3600 - 60, step=60)
        near = [f for f in self.flags() if f[1] == "near_limit"]
        self.assertGreaterEqual(len(near), 3, near)
        self.assertTrue(all(1 <= f[2] <= 60 for f in near), near)
        self.assertLessEqual(len(near), 6, "re-sent before expiry, not every tick")

    def test_AC_3_5_hub_without_the_route_still_pauses_locally_and_retries(self):
        self.hub.flag_status = 404
        self.u.force_near(NOW, minutes=30)
        d = self.daemon()
        self.run_for(d, NOW, NOW + 300, step=30)
        self.assertEqual(self.hub.names("claim"), [])
        self.assertGreaterEqual(len(self.flags()), 2, "a refused flag is tried again")

    def test_AC_3_5_unreachable_hub_does_not_raise(self):
        def boom(state_, ttl_min=None):
            raise OSError("network down")
        self.hub.set_usage = boom
        self.u.force_near(NOW, minutes=30)
        d = self.daemon()
        self.run_for(d, NOW, NOW + 120, step=30)
        self.assertEqual(self.hub.names("claim"), [])

    def test_AC_3_7_unreadable_usage_file_keeps_near(self):
        self.u.force_near(NOW, minutes=30)
        d = self.daemon()
        self.run_for(d, NOW, NOW + 60, step=30)
        with open(self.u.path, "w") as f:
            f.write("{broken")
        self.run_for(d, NOW + 90, NOW + 600, step=30)
        self.assertEqual(self.hub.names("claim"), [])
        self.assertNotIn(("usage", "ok", None), self.flags())

    def test_AC_3_7_unreadable_file_with_logs_present_keeps_near(self):
        self.u.force_near(NOW, minutes=30)
        d = self.daemon()
        self.run_for(d, NOW, NOW + 60, step=30)
        with open(self.u.path, "w") as f:
            f.write("{broken")
        write_log(os.path.join(self.state_dir, "logs", "1-1.json"), event(u5=0.1), RESULT)
        self.run_for(d, NOW + 90, NOW + 600, step=30)
        self.assertEqual(self.hub.names("claim"), [])
        with open(self.u.path) as f:
            self.assertEqual(f.read(), "{broken", "a scan must not replace an unreadable usage file")

    def test_AC_3_3_logs_from_before_usage_ok_are_not_read_again(self):
        p = os.path.join(self.state_dir, "logs", "1-1.json")
        write_log(p, event(u5=0.99), RESULT)
        os.utime(p, (NOW - 50, NOW - 50))
        self.u.clear(NOW)
        with open(self.u.path) as f:
            data = json.load(f)
        data.pop("scanned_mtime", None)  # as if the scan raced the clear and never saw it
        with open(self.u.path, "w") as f:
            json.dump(data, f)
        self.u.scan(NOW + 5)
        self.assertEqual(self.u.current(NOW + 10, threshold=90)["state"], "ok")

    def test_AC_3_7_restart_while_near_with_unreadable_file_stays_paused(self):
        self.u.force_near(NOW, minutes=30)
        d = self.daemon()
        self.run_for(d, NOW, NOW + 60, step=30)
        with open(self.u.path, "w") as f:
            f.write("{broken")
        d2 = self.daemon()
        self.hub.calls.clear()
        self.run_for(d2, NOW + 90, NOW + 300, step=30)
        self.assertEqual(self.hub.names("claim"), [])

    def test_AC_3_7_log_without_events_keeps_near(self):
        self.log = os.path.join(self.state_dir, "logs", "1-1.json")
        write_log(self.log, event(u5=0.95), RESULT)
        self.u.scan(NOW)
        write_log(os.path.join(self.state_dir, "logs", "1-2.json"), RESULT)
        self.u.scan(NOW + 10)
        self.assertEqual(self.u.current(NOW + 20, threshold=90)["state"], "near_limit")

    def test_AC_3_4_daemon_reads_the_run_logs(self):
        write_log(os.path.join(self.state_dir, "logs", "1-1.json"), event(u5=0.97), RESULT)
        d = self.daemon()
        self.run_for(d, NOW, NOW + 60, step=30)
        self.assertEqual(self.hub.names("claim"), [])
        self.assertEqual(self.flags()[0][1], "near_limit")

    def test_AC_3_4_no_usage_configured_changes_nothing(self):
        d = super().daemon()
        self.run_for(d, NOW, NOW + 60, step=30)
        self.assertEqual(self.flags(), [])
        self.assertGreater(len(self.hub.names("claim")), 0)


class StreamTest(unittest.TestCase):
    def test_AC_3_6_claude_runs_with_stream_json(self):
        with tmpdir() as t:
            for argv in (kit.controller_command(t, "p", SIDS[0], "opsctl-j1", t, "").argv,
                         kit.controller_resume_command(t, SIDS[0], "x", "opsctl-j1", t, "").argv):
                self.assertEqual(argv[argv.index("--output-format") + 1], "stream-json")
                self.assertIn("--verbose", argv)

    def test_AC_3_6_result_comes_from_the_last_result_line(self):
        with tmpdir() as t:
            p = os.path.join(t, "1-1.json")
            write_log(p, {"type": "system", "subtype": "init"}, event(), dict(RESULT, result="OPSCTL DONE x"),
                      "not json at all")
            h = ProcHandle(mock.Mock(pid=1), p)
            self.assertEqual(h.result(), ("OPSCTL DONE x", SIDS[0]))
            self.assertEqual(h.rate_limit()["unifiedWindows"]["five_hour"]["utilization"], 0.17)

    def test_AC_3_6_old_single_json_output_still_reads(self):
        with tmpdir() as t:
            p = os.path.join(t, "1-1.json")
            with open(p, "w") as f:
                json.dump(dict(RESULT, result="hi"), f, indent=1)
            self.assertEqual(ProcHandle(mock.Mock(pid=1), p).result(), ("hi", SIDS[0]))


class LimitHandle(FakeHandle):
    def __init__(self, *a, info=None, **k):
        super().__init__(*a, **k)
        self.info = info

    def rate_limit(self):
        return self.info


class RunLimitTest(DaemonCase):
    def test_AC_3_6_usage_limit_turn_fails_with_a_usage_note(self):
        info = event(u5=1.0, status="rejected", s5="rejected")["rate_limit_info"]
        self.la.add(LimitHandle("You've hit your session limit · resets 3pm", SIDS[0], rc=1, info=info))
        r = self.make_run(dict(JOB))
        r.start(NOW)
        r.tick(NOW + 1)
        self.assertIsNotNone(r.outcome, "a usage-limit turn ends the run at once")
        kind, _, note = r.outcome
        self.assertEqual(kind, "failed")
        self.assertTrue(note.startswith("Claude usage limit reached"), note)
        self.assertIn("resets", note)
        self.assertIn("2026-11-25T23:53", note)  # RESET_5H as UTC
        self.assertEqual(r.limit_hit, RESET_5H)

    def test_AC_3_6_text_only_limit_hit_has_no_reset(self):
        self.la.add(FakeHandle("Claude AI usage limit reached|1795650000", SIDS[0], rc=1))
        r = self.make_run(dict(JOB))
        r.start(NOW)
        r.tick(NOW + 1)
        self.assertTrue(r.outcome and r.outcome[2].startswith("Claude usage limit reached"), r.outcome)
        self.assertEqual(r.limit_hit, 1795650000, "the old message carries its reset time")

    def test_AC_3_6_daemon_records_a_limit_hit_and_pauses(self):
        self.hub = FlagHub()
        u = usage.Usage(self.state_dir, logs_dir=os.path.join(self.state_dir, "logs")) if usage else None
        self.assertIsNotNone(u)
        info = event(u5=1.0, status="rejected", s5="rejected")["rate_limit_info"]
        self.hub.jobs.append(dict(JOB))
        self.la.add(LimitHandle("You've hit your session limit", SIDS[0], rc=1, info=info))
        d = super().daemon()
        d.usage, d.usage_threshold = u, 90
        self.run_for(d, NOW, NOW + 120, step=30)
        self.assertEqual(len(self.hub.names("claim")), 1)
        self.assertIn(("usage", "near_limit"), [f[:2] for f in self.hub.names("usage")])
        self.assertTrue(self.hub.names("complete")[0][4].startswith("attempt 1 failed on"))
        self.assertIn("usage limit", self.hub.names("complete")[0][4])

    def test_AC_3_6_ordinary_error_still_needs_two_exits(self):
        self.la.add(FakeHandle("some crash", SIDS[0], rc=1), FakeHandle("again", SIDS[0], rc=1, ticks=0))
        r = self.make_run(dict(JOB))
        r.start(NOW)
        r.tick(NOW + 1)
        self.assertIsNone(r.outcome)
        self.assertFalse(getattr(r, "limit_hit", None))


if __name__ == "__main__":
    unittest.main()
