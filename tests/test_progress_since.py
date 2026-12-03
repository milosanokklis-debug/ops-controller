"""Contract v3.33: incremental progress reads (GET /jobs?progress_since=<cursor>)."""
import unittest
from unittest import mock

from opsctl import hub as hubmod
from opsctl.hub import HubError
from tests.fakes import FakeHubCli, tmpdir
from tests.memhub3 import World
from tests.test_listener import Case

T0 = 1795640000


def entry(w, jid, text, at=T0):
    w.progress.append({"id": w._id("p"), "job_id": jid, "at": at, "actor": "device:d1", "text": text,
                       "issue_url": None, "pr_url": None, "step": None, "of": None})


class HubClientTest(unittest.TestCase):
    def test_step3_cli_paths_carry_progress_since(self):
        tmp = tmpdir()
        self.addCleanup(tmp.cleanup)
        fake = FakeHubCli(tmp.name)
        hub = hubmod.CliHub(cli="ops-hub", env=fake.env)
        fake.respond("GET", "/jobs?open=1&progress_since=2", [200, []])
        fake.respond("GET", "/jobs/j1?progress_since=0", [200, {"id": "j1"}])
        self.assertEqual(hub.jobs(open_only=True, progress_since=2), [])
        self.assertEqual(hub.job("j1", progress_since=0), {"id": "j1"})
        hub.jobs(open_only=True)
        hub.job("j1")
        self.assertEqual([c[2] for c in fake.calls()],
                         ["/jobs?open=1&progress_since=2", "/jobs/j1?progress_since=0", "/jobs?open=1", "/jobs/j1"])

    def test_step3_fake_hub_honours_progress_since(self):
        w = World(now=T0)
        hub = w.device("d1", "personal")
        jid = w.create_job("personal", "o/r", "T", "p")
        for t in ("a", "b", "c"):
            entry(w, jid, t)
        got = hub.jobs(open_only=True, progress_since=2)[0]
        self.assertEqual([(e["seq"], e["text"]) for e in got["progress"]], [(3, "c")])
        self.assertEqual(got["progress_cursor"], 3)
        self.assertEqual([e["seq"] for e in hub.job(jid, progress_since=0)["progress"]], [1, 2, 3])
        plain = hub.jobs(open_only=True)[0]
        self.assertNotIn("progress_cursor", plain)
        self.assertNotIn("seq", plain["progress"][0])
        w.no_progress_since = True
        with self.assertRaises(HubError) as e:
            hub.jobs(open_only=True, progress_since=0)
        self.assertEqual(e.exception.status, 422)


class ListenerTest(Case):
    def setUp(self):
        super().setUp()
        self.logs = []
        self.L = self.make(log=self.logs.append)

    def lists(self, hub=None):
        return [c for c in (hub or self.hub).calls if c[0] == "jobs"]

    def full_reads(self, hub=None):
        return [c for c in (hub or self.hub).calls if c[0] == "job" and c[2:] == (0,)]

    def poll(self, L=None):
        seen = []
        with mock.patch("opsctl.listener.plan", side_effect=lambda jobs, lane: seen.append(jobs) or []):
            (L or self.L)._poll(self.w.now)
        return {j["id"]: j for j in seen[-1]}

    def texts(self, job):
        return [e["text"] for e in job["progress"]]

    def test_step4a_second_poll_sends_the_cursor_and_plan_sees_every_entry_once(self):
        jid = self.approved()
        entry(self.w, jid, "one")
        entry(self.w, jid, "two")  # same `at` as "one"
        self.L.started = True
        self.poll()
        entry(self.w, jid, "three")  # same `at` again
        got = self.poll()[jid]
        self.assertEqual(self.lists()[-1][-1], 2)
        self.assertEqual(self.texts(got), ["one", "two", "three"])
        self.assertEqual(self.texts(self.poll()[jid]), ["one", "two", "three"])

    def test_step4b_a_restarted_listener_sends_its_stored_cursor_and_reads_nothing_in_full(self):
        jid = self.w.create_job("personal", "me/app", "Draft", "p")  # open, and nothing claims it
        entry(self.w, jid, "one")
        self.run_for(2)
        entry(self.w, jid, "two")
        self.run_for(40)
        hub2 = self.w.device("d1", "personal")
        L2 = self.make(hub=hub2)
        L2.tick(self.w.now)
        self.assertEqual(self.lists(hub2)[0][-1], 2)
        self.assertEqual(self.full_reads(hub2), [])
        self.assertEqual(self.texts(self.poll(L2)[jid]), ["one", "two"])

    def test_step4c_a_new_job_is_read_in_full_once(self):
        a = self.approved()
        entry(self.w, a, "a1")
        self.L.started = True
        self.poll()
        b = self.approved(repo="me/other")
        entry(self.w, b, "b1")
        entry(self.w, a, "a2")
        entry(self.w, b, "b2")
        got = self.poll()
        self.assertEqual(self.texts(got[b]), ["b1", "b2"])
        self.assertEqual(self.texts(got[a]), ["a1", "a2"])
        self.poll()
        self.assertEqual([c[1] for c in self.full_reads()], [b])

    def test_step4a_a_job_ahead_of_the_smallest_cursor_gets_no_repeated_entry(self):
        a = self.w.create_job("personal", "me/app", "A", "p")
        b = self.w.create_job("personal", "me/app", "B", "p")
        for jid, t in ((a, "a1"), (b, "b1"), (b, "b2")):
            entry(self.w, jid, t)
        self.L.started = True
        self.poll()
        self.L.progress[a]["cursor"] = 1  # a is behind: the poll sends 1, and b's b1 and b2 come back again
        entry(self.w, a, "a2")
        got = self.poll()
        self.assertEqual(self.lists()[-1][-1], 1)
        self.assertEqual(self.texts(got[b]), ["b1", "b2"])
        self.assertEqual(self.texts(got[a]), ["a1", "a2"])

    def test_step4d_an_old_hub_gets_open_1_without_the_cursor_and_is_logged_once(self):
        self.w.no_progress_since = True
        jid = self.approved()
        entry(self.w, jid, "one")
        self.L.started = True
        self.poll()
        entry(self.w, jid, "two")
        got = self.poll()[jid]
        self.assertEqual(self.texts(got), ["one", "two"])
        self.assertEqual([c[3:] for c in self.lists()], [(True, 0), (), ()])
        self.assertEqual(len([m for m in self.logs if "progress_since" in m]), 1)
        self.assertTrue(self.L.open_ok)


if __name__ == "__main__":
    unittest.main()
