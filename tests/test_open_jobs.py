"""Hub reads: the updater, status and listener dry run list open jobs only; `opsctl job` reads one job by id."""
import io
import unittest

from opsctl import jobcli, status, updater
from opsctl.hub import CliHub
from opsctl.listen import common
from tests.fakes import FakeHubCli, tmpdir


class OpenJobsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.fake = FakeHubCli(self.tmp.name)
        self.hub = CliHub(cli="ops-hub", env=self.fake.env)

    def tearDown(self):
        self.tmp.cleanup()

    def gets(self):
        return [c[2] for c in self.fake.calls() if c[1] == "GET"]

    def test_AC_5_1_status_and_dry_run_send_open_and_the_update_gate_reads_no_hub(self):
        self.fake.respond("GET", "/jobs?open=1", [200, [{"id": "j1", "state": "building"}]])
        u = updater.Updater(self.hub, self.tmp.name, self.tmp.name, self.tmp.name, "personal", "me@pc",
                            env={"HOME": self.tmp.name})
        self.assertIsNone(u.blocked())
        self.assertEqual(status.hub_view(self.hub)["jobs"], [{"id": "j1", "state": "building"}])
        common.dry_run(self.hub, "personal", io.StringIO())
        self.assertEqual(self.gets(), ["/jobs?open=1"] * 2)

    def test_AC_5_2_find_reads_one_job(self):
        self.fake.respond("GET", "/jobs/j1", [200, {"id": "j1", "state": "done"}])
        self.fake.respond("GET", "/jobs/j2", [404, {"error": "not_found"}])
        self.assertEqual(jobcli._find(self.hub, "j1"), {"id": "j1", "state": "done"})
        self.assertIsNone(jobcli._find(self.hub, "j2"))
        self.assertEqual(self.gets(), ["/jobs/j1", "/jobs/j2"])


if __name__ == "__main__":
    unittest.main()
