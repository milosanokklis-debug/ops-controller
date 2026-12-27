"""Step 3: usage-limit detection from what Claude Code reports locally, and the hub usage flag."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

from opsctl import cli, state
from opsctl.proc import ProcHandle
from tests.fakes import FakeHandle, tmpdir
from tests.test_listener import SIDS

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


class WeeklyTest(UsageCase):
    """Projects phase 3 step 4: the seven_day reading the project cap divides by."""
    def test_P3_4_newest_reading_wins(self):
        self.u.record_statusline({"rate_limits": {"seven_day": {"used_percentage": 10, "resets_at": RESET_7D + 60}}},
                                 NOW - 500)
        self.log("1-1.json", event(u7=0.40), RESULT, mtime=NOW - 10)
        self.u.scan(NOW)
        self.assertEqual(self.u.weekly(NOW), {"pct": 40, "resets_at": RESET_7D})

    def test_P3_4_newer_statusline_wins_over_older_stream(self):
        self.log("1-1.json", event(u7=0.40), RESULT, mtime=NOW - 500)
        self.u.scan(NOW)
        self.u.record_statusline({"rate_limits": {"seven_day": {"used_percentage": 55, "resets_at": RESET_7D}}}, NOW - 10)
        self.assertEqual(self.u.weekly(NOW), {"pct": 55, "resets_at": RESET_7D})

    def test_P3_4_no_reading_or_a_passed_reset_is_none(self):
        self.assertIsNone(self.u.weekly(NOW))
        self.log("1-1.json", event(u7=0.40), RESULT, mtime=NOW - 10)
        self.u.scan(NOW)
        self.assertIsNone(self.u.weekly(RESET_7D))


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






class StreamTest(unittest.TestCase):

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


class LimitHitTest(unittest.TestCase):
    """Job 202e8ebc step 3: a run that stopped on the Claude usage limit, and when the limit resets."""
    FIX = os.path.join(os.path.dirname(__file__), "fixtures", "limits")
    NOW = NOW  # 2026-11-25T20:53:20Z

    def setUp(self):
        self.assertTrue(hasattr(usage, "limit_hit"), "usage.limit_hit is missing")

    def hit(self, name):
        return usage.limit_hit(os.path.join(self.FIX, name), self.NOW)

    def test_S3_1_rejected_event_is_a_hit_with_the_event_reset(self):
        self.assertEqual(self.hit("rejected_event.json"), (True, 1795651200))

    def test_S3_1_epoch_message(self):
        self.assertEqual(self.hit("epoch_message.json"), (True, 1795660000))

    def test_S3_1_resets_time_is_the_next_one_in_local_time(self):
        with mock.patch.dict(os.environ, {"TZ": "UTC"}):
            usage.time.tzset()
            self.addCleanup(usage.time.tzset)
            self.assertEqual(self.hit("resets_local.json"), (True, 1795705200))  # 2026-11-26 15:00Z
            self.assertEqual(self.hit("session_limit.json"), (True, 1795663800))  # 2026-11-26 03:30Z

    def test_S3_1_resets_time_in_the_named_zone(self):
        self.assertEqual(self.hit("resets_zone.json"), (True, 1795701600))  # 15:00 Europe/Berlin

    def test_S3_1_limit_message_without_a_reset(self):
        self.assertEqual(self.hit("no_reset.json"), (True, None))

    def test_S3_1_normal_errors_and_normal_text_are_no_hit(self):
        self.assertEqual(self.hit("api_error.json"), (False, None))
        self.assertEqual(self.hit("normal_end.json"), (False, None))
        self.assertEqual(usage.limit_hit(os.path.join(self.FIX, "missing.json"), self.NOW), (False, None))

    def test_S3_1_only_a_rejected_event_counts_not_a_rejected_window_under_an_allowed_status(self):
        self.assertEqual(self.hit("window_rejected_allowed.json"), (False, None))

    def test_S3_1_a_context_limit_is_no_usage_limit(self):
        self.assertEqual(self.hit("context_limit.json"), (False, None))


class LoginHitTest(unittest.TestCase):
    """Job 54e8e0a2 step 1: a run that ended because the Claude login expired, by Claude Code's own error lines only."""
    FIX = LimitHitTest.FIX
    EXPIRED = "Failed to authenticate: this login reached its time limit and cannot be renewed."

    def log(self, *lines):
        f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
        self.addCleanup(os.remove, f.name)
        with f:
            f.write("".join(json.dumps(x) + "\n" for x in lines))
        return f.name

    def said(self, text, **kw):
        model = "<synthetic>" if kw.get("error") else "claude-opus-5-5"
        return dict({"type": "assistant", "message": {"model": model, "content": [{"type": "text", "text": text}]}}, **kw)

    def ended(self, text, is_error=True, **kw):
        return dict({"type": "result", "is_error": is_error, "result": text}, **kw)

    def setUp(self):
        self.assertTrue(hasattr(usage, "login_hit"), "usage.login_hit is missing")

    def test_S1_an_expired_login_is_a_hit(self):
        self.assertTrue(usage.login_hit(os.path.join(self.FIX, "login_expired.json")))

    def test_S1_either_error_code_or_the_text_alone_is_enough(self):
        for lines in ([self.said("Sign in again.", error="login_expired")],
                      [self.said("Sign in again.", error="authentication_failed"), self.ended("")],
                      [self.ended("Sign in again.", error="login_expired")],
                      [self.ended(self.EXPIRED)]):
            self.assertTrue(usage.login_hit(self.log(*lines)), lines)

    def test_S1_the_result_that_repeats_the_failed_login_in_other_words_is_a_hit(self):
        for code in ("authentication_failed", "login_expired"):
            text = "Login expired \u00b7 Please run /login"
            self.assertTrue(usage.login_hit(self.log(self.said(text, error=code), self.ended(text))), code)
            self.assertFalse(usage.login_hit(self.log(self.said("x"), self.ended(text))))

    def test_S1_other_ends_are_no_hit(self):
        for name in ("normal_end.json", "api_error.json", "epoch_message.json", "rejected_event.json",
                     "login_tool_text.json", "missing.json"):
            self.assertFalse(usage.login_hit(os.path.join(self.FIX, name)), name)

    def test_S1_the_agents_own_text_is_no_hit(self):
        self.assertFalse(usage.login_hit(self.log(self.said("gh says authentication_failed. " + self.EXPIRED))))
        self.assertFalse(usage.login_hit(self.log(self.ended(self.EXPIRED, is_error=False))))

    def test_S1_only_the_error_the_run_ended_on_counts(self):
        failed = self.said(self.EXPIRED, error="authentication_failed")
        for rest in ([self.ended("Done.", is_error=False)], [self.said("Signed in again, going on.")],
                     [self.ended("API Error: 500")], [self.said("", error="rate_limit")]):
            self.assertFalse(usage.login_hit(self.log(failed, *rest)), rest)


if __name__ == "__main__":
    unittest.main()
