"""hub v3.43: the listener reads GET /changes each poll and the full job list only when the hub changed, at least
every 300 s, and every poll from a hub without the route (404). The console's idle poll is 60 s."""
import tempfile
import unittest

from opsctl import console
from opsctl.hub import CliHub, HubError
from tests.fakes import FakeHubCli
from tests.test_listener import T0, Case


class ChangesClientTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fake = FakeHubCli(self.tmp.name)
        self.hub = CliHub(cli=self.fake.path, env=self.fake.env)

    def tearDown(self):
        self.tmp.cleanup()

    def test_changes_asks_since_the_last_seq_and_an_old_hub_gives_none(self):
        self.fake.respond("GET", "/changes?since=4", [200, {"seq": 5, "changed": True}])
        self.assertEqual(getattr(self.hub, "changes", lambda s: None)(4), {"seq": 5, "changed": True})
        self.fake.respond("GET", "/changes", [404, {"error": "not_found", "detail": "no such route"}])
        self.assertIsNone(self.hub.changes(None))
        self.fake.respond("GET", "/changes", [500, {"error": "internal"}])
        with self.assertRaises(HubError):
            self.hub.changes(None)


class ChangesPollTest(Case):
    def setUp(self):
        super().setUp()
        self.changes, self.lists = [], []
        real = self.hub.jobs
        self.hub.jobs = lambda *a, **k: (self.lists.append(1), real(*a, **k))[1]

    def answer(self, f):
        self.hub.changes = lambda since: (self.changes.append(since), f(since))[1]

    def poll(self, times, every=30, start=T0):
        for i in range(times):
            self.L.tick(start + every * i)

    def test_an_unchanged_hub_is_listed_once_and_asked_for_changes_every_poll(self):
        self.answer(lambda since: {"seq": 7, "changed": since != 7})
        self.poll(5)
        self.assertEqual(len(self.changes), 5)
        self.assertEqual(len(self.lists), 1)
        self.assertEqual(self.changes[1:], [7, 7, 7, 7])

    def test_a_change_lists_again(self):
        seqs = iter([1, 1, 2, 2])
        self.answer(lambda since: (lambda s: {"seq": s, "changed": since != s})(next(seqs)))
        self.poll(4)
        self.assertEqual(len(self.lists), 2)

    def test_the_list_is_read_at_least_every_300_s(self):
        self.answer(lambda since: {"seq": 7, "changed": since != 7})
        self.poll(12)  # T0 .. T0 + 330
        self.assertEqual(len(self.lists), 2)

    def test_an_old_hub_without_changes_is_listed_every_poll_and_asked_once(self):
        self.answer(lambda since: None)  # CliHub.changes: None for a 404
        self.poll(5)
        self.assertEqual(len(self.lists), 5)
        self.assertEqual(len(self.changes), 1)

    def test_a_failed_list_is_tried_again_next_poll(self):
        self.answer(lambda since: {"seq": 7, "changed": since != 7})
        real = self.hub.jobs
        fail = [True]

        def flaky(*a, **k):
            if fail.pop() if fail else False:
                raise HubError("500", 500, {})
            return real(*a, **k)
        self.hub.jobs = flaky
        self.L.tick(T0)
        self.L.tick(self.L.next_poll)
        self.assertEqual(len(self.lists), 1)


class ConsoleIdleTest(unittest.TestCase):
    def test_the_idle_poll_is_60_s(self):
        self.assertEqual(console.IDLE_POLL, 60)


if __name__ == "__main__":
    unittest.main()
