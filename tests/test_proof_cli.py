"""`opsctl job proof run|add|list`: a Builder records machine-checkable proofs of its steps on the hub job."""
import json
import os
import subprocess

from tests.fakes import git, tmpdir
from tests.test_jobcli import Case

SHA_RE = r"^[0-9a-f]{40}$"


class ProofCase(Case):
    """A building job; the cwd is a git repo with one commit and origin me/app."""

    def setUp(self):
        super().setUp()
        self.repo = tmpdir()
        self.addCleanup(self.repo.cleanup)
        r = self.repo.name
        git(r, "init", "-q", "-b", "main")
        git(r, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty", "-m", "x")
        git(r, "remote", "add", "origin", "https://github.com/me/app.git")
        self.head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=r, capture_output=True, text=True).stdout.strip()
        cwd = os.getcwd()
        os.chdir(r)
        self.addCleanup(os.chdir, cwd)
        self.building()

    def proofs(self):
        return [p for p in self.w.proofs if p["job_id"] == self.jid]


class ProofRunTest(ProofCase):
    def test_run_records_a_failing_command_and_exits_with_its_code(self):
        rc, out = self.run_("builder", "proof", "run", "--step", "1", "--kind", "test-red", "--", "false")
        self.assertEqual(rc, 1, out)
        [p] = self.proofs()
        self.assertEqual((p["step"], p["kind"], p["exit_code"], p["sha"], p["repo"], p["command"]),
                         ("1", "test-red", 1, self.head, "me/app", "false"))

    def test_run_passing_command_prints_its_output(self):
        rc, out = self.run_("builder", "proof", "run", "--step", "2", "--kind", "test-green", "--", "echo", "hello")
        self.assertEqual(rc, 0, out)
        self.assertIn("hello", out)
        [p] = self.proofs()
        self.assertEqual((p["exit_code"], p["excerpt"].strip()), (0, "hello"))

    def test_run_keeps_the_last_2000_chars(self):
        script = "print('a' * 4996 + 'TAIL', end='')"
        rc, out = self.run_("builder", "proof", "run", "--step", "1", "--kind", "test-green", "--",
                            "python3", "-c", script)
        self.assertEqual(rc, 0, out)
        [p] = self.proofs()
        self.assertEqual(len(p["excerpt"]), 2000)
        self.assertTrue(p["excerpt"].endswith("TAIL"))

    def test_run_redacts_token_looking_strings(self):
        tok = "ghp_" + "A" * 36
        rc, out = self.run_("builder", "proof", "run", "--step", "1", "--kind", "command", "--", "echo", tok)
        self.assertEqual(rc, 0, out)
        [p] = self.proofs()
        self.assertNotIn(tok, p["excerpt"])
        self.assertNotIn(tok, p["command"])

    def test_run_of_a_missing_program_records_127(self):
        rc, out = self.run_("builder", "proof", "run", "--step", "1", "--kind", "command", "--", "no-such-prog-xyz")
        self.assertEqual(rc, 127, out)
        self.assertEqual(self.proofs()[0]["exit_code"], 127)

    def test_run_needs_a_command(self):
        rc, out = self.run_("builder", "proof", "run", "--step", "1", "--kind", "lint")
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.proofs(), [])

    def test_hub_refusal_is_not_silent(self):
        self.w.jobs[self.jid]["state"] = "done"
        rc, out = self.run_("builder", "proof", "run", "--step", "1", "--kind", "lint", "--", "true")
        self.assertEqual(rc, 1, out)
        self.assertIn("not recorded", out)


class ProofAddTest(ProofCase):
    def test_add_a_ci_link_at_the_head(self):
        rc, out = self.run_("builder", "proof", "add", "--step", "done:1", "--kind", "ci", "--exit-code", "0",
                            "--link", "https://github.com/me/app/actions/runs/7")
        self.assertEqual(rc, 0, out)
        [p] = self.proofs()
        self.assertEqual((p["step"], p["kind"], p["sha"], p["link"], p["exit_code"]),
                         ("done:1", "ci", self.head, "https://github.com/me/app/actions/runs/7", 0))

    def test_add_of_a_test_run_needs_its_command_and_output(self):
        rc, out = self.run_("builder", "proof", "add", "--step", "1", "--kind", "test-green", "--exit-code", "0")
        self.assertEqual(rc, 2, out)
        f = os.path.join(self.sd, "run.txt")
        with open(f, "w") as fh:
            fh.write("1 failed\nAWS_SECRET_ACCESS_KEY=abc123xyz\n{\"api_key\": \"q9w8e7\"}\n")
        rc, out = self.run_("builder", "proof", "add", "--step", "1", "--kind", "test-red", "--exit-code", "1",
                            "--command", "npm test", "--excerpt-file", f)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("abc123xyz", json.dumps(self.w.proofs))
        self.assertNotIn("q9w8e7", json.dumps(self.w.proofs))

    def test_add_reads_and_redacts_the_excerpt_file(self):
        f = os.path.join(self.sd, "review.txt")
        with open(f, "w") as fh:
            fh.write("Checklist: pass\nAuthorization: Bearer abc.def\n" + "z" * 3000)
        rc, out = self.run_("builder", "proof", "add", "--step", "simplicity", "--kind", "simplicity",
                            "--exit-code", "0", "--excerpt-file", f, "--sha", "c" * 40, "--repo", "me/api")
        self.assertEqual(rc, 0, out)
        [p] = self.proofs()
        self.assertEqual((p["sha"], p["repo"], len(p["excerpt"])), ("c" * 40, "me/api", 2000))
        self.assertNotIn("abc.def", json.dumps(self.w.proofs))

    def test_reserved_and_bad_values_are_refused(self):
        for argv in (["--step", "gate: review=PASS", "--kind", "ci"],
                     ["--step", "qa: verdict=PASS", "--kind", "ci"],
                     ["--step", "1", "--kind", "vibes"],
                     ["--step", "seven", "--kind", "ci"],
                     ["--step", "1", "--kind", "ci", "--sha", "abc"]):
            self.refused_(*argv)
        self.assertEqual(self.proofs(), [])

    def refused_(self, *argv):
        rc, out = self.run_("builder", "proof", "add", *argv)
        self.assertEqual(rc, 2, (argv, out))

    def test_list_prints_the_proofs(self):
        self.run_("builder", "proof", "add", "--step", "1", "--kind", "ci", "--exit-code", "0")
        rc, out = self.run_("builder", "proof", "list")
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(out.splitlines()[-1])["kind"], "ci")


class ProofRoleTest(ProofCase):
    def test_qa_kevin_records_only_qa_reruns(self):
        rc, out = self.run_("qa-kevin", "proof", "run", "--step", "qa", "--kind", "rerun", "--", "true")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.run_("qa-kevin", "proof", "run", "--step", "1", "--kind", "test-green", "--", "true")[0], 2)
        self.assertEqual(self.run_("qa-kevin", "proof", "add", "--step", "qa", "--kind", "rerun")[0], 2)
        self.assertEqual(self.run_("steven", "proof", "list")[0], 2)
        self.assertEqual(len(self.proofs()), 1)
