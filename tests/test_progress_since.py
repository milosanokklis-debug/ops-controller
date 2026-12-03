"""Contract v3.32: incremental progress reads (GET /jobs?progress_since=<cursor>)."""
import unittest

from opsctl import hub as hubmod
from opsctl.hub import HubError
from tests.fakes import FakeHubCli, tmpdir
from tests.memhub3 import World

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


if __name__ == "__main__":
    unittest.main()
