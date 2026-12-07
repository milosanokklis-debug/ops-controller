"""`opsctl job kit-fault`: Devops in any lane files a kit fault as one hub-lane job (hub v3.53 POST /kit-faults);
the same fingerprint again is a sighting on it. Token-looking strings never leave the device."""
import io
import os
import unittest

from tests.fakes import tmpdir
from tests.memhub3 import World

CTRL = "milosanokklis-debug/ops-controller"


class KitFault(unittest.TestCase):
    def setUp(self):
        from opsctl import jobcli
        self.jobcli = jobcli
        self.tmp = tmpdir()
        self.w = World()
        self.hub = self.w.device("d1", "personal")
        self.jid = self.w.create_job("personal", "me/app", "t", "p")
        self.w.jobs[self.jid]["state"] = "approved"
        self.hub.claim_stage("approved")
        self.evidence = os.path.join(self.tmp.name, "evidence.txt")
        self.write("error: fix-pr symlink check failed\nworkaround: pushed by hand\n")

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text):
        with open(self.evidence, "w") as f:
            f.write(text)

    def run_(self, role="devops", fingerprint="opsctl-fix-pr-symlink-check", *extra):
        env = {"OPSCTL_JOB_ID": self.jid, "OPSCTL_ROLE": role, "OPSCTL_STATE_DIR": self.tmp.name}
        out = io.StringIO()
        rc = self.jobcli.main(["kit-fault", "--repo", CTRL, "--fingerprint", fingerprint, "--title", "fix-pr trips on a symlink",
                               "--evidence-file", self.evidence, "--fix", "Follow symlinks in the check", *extra],
                              env=env, hub=self.hub, out=out, gh=lambda a: (0, ""))
        return rc, out.getvalue()

    def hub_jobs(self):
        return [j for j in self.w.jobs.values() if j["lane"] == "hub"]

    def test_files_once_then_adds_a_sighting_to_the_same_job(self):
        rc, out = self.run_()
        self.assertEqual(rc, 0, out)
        [job] = self.hub_jobs()
        self.assertEqual(out.strip(), "filed: %s" % job["id"])
        self.assertEqual((job["state"], job["drive"], job["repo"]), ("qualifying", "auto", CTRL))
        self.assertIn("pushed by hand", job["prompt"])
        rc, out = self.run_()
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.strip(), "sighting: %s" % job["id"])
        self.assertEqual(len(self.hub_jobs()), 1)
        self.assertTrue(any(p["job_id"] == job["id"] and p["text"].startswith("kit-fault sighting") for p in self.w.progress))
        mine = [p["text"] for p in self.w.progress if p["job_id"] == self.jid]
        self.assertTrue(any(job["id"] in t and "kit fault" in t for t in mine), mine)

    def test_only_devops_may_run_it(self):
        rc, out = self.run_("builder")
        self.assertEqual(rc, 2, out)
        self.assertIn("may not run `kit-fault`", out)
        self.assertEqual(self.hub_jobs(), [])

    def test_tokens_are_cut_from_the_evidence(self):
        self.write("auth: Bearer abc.def-123\nauthorization: bearer low.er-456\ntoken ghp_AAAABBBBCCCCDDDD1234 and gho_x1 key sk-proj-ZZZ999 fine\n")
        rc, out = self.run_()
        self.assertEqual(rc, 0, out)
        [job] = self.hub_jobs()
        for secret in ("abc.def-123", "low.er-456", "ghp_AAAABBBBCCCCDDDD1234", "gho_x1", "sk-proj-ZZZ999"):
            self.assertNotIn(secret, job["prompt"])
        self.assertIn("fine", job["prompt"])

    def test_a_bad_fingerprint_is_refused(self):
        rc, out = self.run_("devops", "has spaces in it")
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.hub_jobs(), [])

    def test_an_old_hub_says_so_without_a_traceback(self):
        self.w.kit_fault_route = False
        rc, out = self.run_()
        self.assertEqual(rc, 1)
        self.assertIn("hub too old for kit-fault", out)
        self.assertNotIn("Traceback", out)


if __name__ == "__main__":
    unittest.main()
