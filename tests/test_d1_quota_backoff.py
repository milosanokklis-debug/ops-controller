"""hub v3.43: a 503 d1_quota (the D1 daily read limit) makes the listener, console, watchdog and project poll wait
max(300 s, Retry-After) with one clear log line, never a traceback or "unexpected error"."""
import io
import os
import tempfile
import unittest

from opsctl.hub import CliHub, HubError
from tests.fakes import FakeHubCli
from tests.test_console import Case as ConsoleCase
from tests.test_listener import T0, Case
from tests.test_watchdog import WCase

QUOTA = {"error": "d1_quota", "detail": "daily D1 read limit reached; retry after 00:00 UTC"}


def quota(retry_after=1200):
    e = HubError("GET /jobs: 503", 503, dict(QUOTA))
    e.retry_after = retry_after
    return e


def boom(e):
    def f(*a, **k):
        raise e
    return f


class HubErrorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fake = FakeHubCli(self.tmp.name)
        self.hub = CliHub(cli=self.fake.path, env=self.fake.env)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_503_d1_quota_carries_quota_and_retry_after(self):
        self.fake.respond("GET", "/jobs?open=1", [503, QUOTA, 1200])
        with self.assertRaises(HubError) as cm:
            self.hub.jobs(open_only=True)
        e = cm.exception
        self.assertTrue(getattr(e, "quota", False))
        self.assertEqual(getattr(e, "retry_after", None), 1200)
        self.assertEqual(e.quota_wait(T0), 1200)

    def test_without_retry_after_it_waits_until_00_utc_and_at_least_300_s(self):
        self.fake.respond("GET", "/jobs", [503, QUOTA])
        with self.assertRaises(HubError) as cm:
            self.hub.jobs()
        self.assertTrue(hasattr(cm.exception, "quota_wait"), "HubError.quota_wait is missing")
        self.assertIsNone(cm.exception.retry_after)
        day = 86400 * 20000
        self.assertEqual(cm.exception.quota_wait(day - 3600), 3600)
        self.assertEqual(cm.exception.quota_wait(day - 10), 300)

    def test_other_errors_are_not_quota(self):
        self.assertTrue(hasattr(HubError("x"), "quota"), "HubError.quota is missing")
        self.assertFalse(HubError("x", 500, {"error": "internal"}).quota)
        self.assertFalse(HubError("x", 503, {"error": "db_unavailable"}).quota)
        self.assertFalse(HubError("x").quota)


class ListenerQuotaTest(Case):
    def setUp(self):
        super().setUp()
        self.logs = []
        self.L = self.make(log=self.logs.append)

    def test_the_poll_waits_retry_after_and_logs_one_clear_line(self):
        self.hub.jobs = boom(quota(1200))
        self.L.tick(T0)
        self.assertEqual(self.L.next_poll, T0 + 1200)
        lines = [m for m in self.logs if "D1 daily read limit" in m]
        self.assertEqual(lines, ["hub D1 daily read limit reached (503 d1_quota); next try in 1200 s"])
        self.assertFalse([m for m in self.logs if "unexpected error" in m or "Traceback" in m])

    def test_a_short_retry_after_still_waits_300_s(self):
        self.hub.jobs = boom(quota(20))
        self.L.tick(T0)
        self.assertEqual(self.L.next_poll, T0 + 300)

    def test_a_500_keeps_the_old_backoff(self):
        self.hub.jobs = boom(HubError("500", 500, {"error": "internal"}))
        self.L.tick(T0)
        self.assertEqual(self.L.next_poll, T0 + 60)
        self.assertFalse([m for m in self.logs if "D1 daily read limit" in m])

    def test_the_project_poll_waits_too(self):
        self.hub.list_projects = boom(quota(900))
        self.L._scribe_projects(T0)
        self.assertEqual(self.L.project_next, T0 + 900)
        self.assertTrue([m for m in self.logs if "D1 daily read limit" in m])


class ConsoleQuotaTest(ConsoleCase):
    def test_the_next_pending_read_is_at_least_300_s_later(self):
        logs = []
        self.C.log = logs.append
        self.hub.pending = boom(quota(30))
        self.C.tick(self.now)
        self.assertGreaterEqual(self.C.next_poll, self.now + 300)
        self.assertTrue([m for m in logs if "D1 daily read limit" in m])

    def test_a_claim_quota_error_waits_retry_after(self):
        self.hub.claim = boom(quota(1500))
        self.C.terminals[1].claim_now = True
        self.C.tick(self.now)
        self.assertEqual(self.C.next_poll, self.now + 1500)


class WatchdogQuotaTest(WCase):
    def test_it_logs_one_line_and_skips_runs_until_the_wait_ends(self):
        calls = []

        def jobs(*a, **k):
            calls.append(1)
            raise quota(1200)
        self.hub.jobs = jobs
        n, out = self.wd(at=T0)
        self.assertEqual(n, 0)
        self.assertIn("hub D1 daily read limit reached (503 d1_quota); next try in 1200 s", out)
        self.assertNotIn("cannot list jobs", out)
        self.wd(at=T0 + 600)
        self.assertEqual(len(calls), 1)
        self.wd(at=T0 + 1200)
        self.assertEqual(len(calls), 2)


if __name__ == "__main__":
    unittest.main()
