"""`opsctl job repo-create`: a new empty GitHub repo under the lane's account, on request."""
import io
import json
import os
import subprocess
import unittest
from unittest import mock

from opsctl import jobcli
from opsctl.hub import HubError
from tests.fakes import tmpdir
from tests.memhub3 import World

NOT_FOUND = (1, "GraphQL: Could not resolve to a Repository with the name 'acct/new-repo'.")


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.sd = self.tmp.name
        self.w = World()
        self.hub = self.w.device("d1", "personal")
        self.jid = self.w.create_job("personal", "acct/app", "t", "x")
        self.w.jobs[self.jid]["state"] = "approved"
        self.hub.claim_stage("approved")
        self.gh_calls = []
        self.view = NOT_FOUND
        self.create = (0, "https://github.com/acct/new-repo\n")
        self.conf = {"github": {"default": "acct", "accounts": {}}}

    def tearDown(self):
        self.tmp.cleanup()

    def run_(self, role, *argv):
        sp = os.path.join(self.sd, "settings.json")
        with open(sp, "w") as f:
            json.dump(self.conf, f)
        env = {"OPSCTL_STATE_DIR": self.sd, "OPSCTL_SETTINGS": sp, "OPSCTL_ROLE": role,
               "OPSCTL_JOB_ID": self.jid, "OPSCTL_WORK_ROOT": os.path.join(self.sd, "code")}
        out = io.StringIO()

        def gh(a):
            self.gh_calls.append(list(a))
            return self.view if a[:2] == ["repo", "view"] else self.create
        rc = jobcli.main(["repo-create", *argv], env=env, hub=self.hub, out=out, gh=gh)
        return rc, out.getvalue()

    def creates(self):
        return [c for c in self.gh_calls if c[:2] == ["repo", "create"]]

    def logged(self):
        return [p["text"] for p in self.w.progress if p["text"].startswith("repo-create:")]

    def assert_one_entry(self, *wants):
        log = self.logged()
        self.assertEqual(len(log), 1, log)
        for want in ("https://github.com/acct/new-repo", *wants):
            self.assertIn(want, log[0])


class CreateTest(Case):
    def test_creates_private_and_logs(self):
        rc, out = self.run_("devops", "--name", "new-repo")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.creates(), [["repo", "create", "acct/new-repo", "--private"]])
        self.assertEqual(self.gh_calls[0], ["repo", "view", "acct/new-repo", "--json", "name"])
        log = self.logged()
        self.assertEqual(len(log), 1)
        self.assertIn("https://github.com/acct/new-repo", log[0])
        self.assertIn("private", log[0])

    def test_builder_may_too(self):
        self.assertEqual(self.run_("builder", "--name", "new-repo")[0], 0)

    def test_existing_repo_is_refused(self):
        self.view = (0, '{"name":"new-repo"}')
        rc, out = self.run_("devops", "--name", "new-repo")
        self.assertEqual(rc, 2)
        self.assertIn("refused", out)
        self.assertEqual(self.creates(), [])
        self.assert_one_entry("already exists", "requested private")

    def test_other_view_failure_does_not_create(self):
        self.view = (1, "HTTP 502: bad gateway")
        rc, _ = self.run_("devops", "--name", "new-repo", "--public")
        self.assertEqual(rc, 2)
        self.assertEqual(self.creates(), [])
        self.assert_one_entry("failed", "HTTP 502", "requested public")

    def test_bad_names_refused_before_gh(self):
        for name in ("../x", "a/b", ".git", "..", "a b", "x" * 101):
            rc, _ = self.run_("devops", "--name", name)
            self.assertEqual(rc, 2, name)
        self.assertEqual(self.gh_calls, [])

    def test_other_roles_refused(self):
        rc, out = self.run_("qualifier", "--name", "new-repo")
        self.assertEqual(rc, 2)
        self.assertEqual(self.gh_calls, [])

    def test_public_readme_description(self):
        self.run_("devops", "--name", "new-repo", "--public", "--readme", "--description", "d")
        self.assertEqual(self.creates(), [["repo", "create", "acct/new-repo", "--public", "--description", "d",
                                           "--add-readme"]])

    def test_job_repo_on_another_account_refused(self):
        self.conf = {"github": {"default": "acct", "accounts": {"acct/app": "other"}}}
        rc, out = self.run_("devops", "--name", "new-repo")
        self.assertEqual(rc, 2)
        self.assertEqual(self.gh_calls, [])

    def test_no_default_account_refused(self):
        self.conf = {"github": {"default": None, "accounts": {}}}
        self.assertEqual(self.run_("devops", "--name", "new-repo")[0], 2)
        self.assertEqual(self.gh_calls, [])

    def test_job_without_repo_uses_the_default_account(self):
        self.w.jobs[self.jid]["repo"] = None
        self.assertEqual(self.run_("devops", "--name", "new-repo")[0], 0)
        self.assertEqual(len(self.creates()), 1)

    def test_create_failure_is_logged(self):
        self.create = (1, "boom")
        rc, _ = self.run_("devops", "--name", "new-repo")
        self.assertEqual(rc, 1)
        self.assert_one_entry("failed", "boom", "requested private")

    def test_url_is_printed_even_when_the_hub_log_fails(self):
        with mock.patch.object(self.hub, "progress", side_effect=HubError(409, "lease_lost")):
            rc, out = self.run_("devops", "--name", "new-repo")
        self.assertEqual(rc, 1)
        self.assertIn("https://github.com/acct/new-repo", out)


class CloneTest(Case):
    def setUp(self):
        super().setUp()
        self.bare = os.path.join(self.sd, "origin", "new-repo.git")
        subprocess.run(["git", "init", "-q", "--bare", self.bare], check=True)
        env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "url.%s/.insteadOf" % os.path.dirname(self.bare),
               "GIT_CONFIG_VALUE_0": "https://github.com/acct"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        self.dest = os.path.join(self.sd, "code", "new-repo")

    def test_clone_is_managed(self):
        rc, out = self.run_("devops", "--name", "new-repo", "--clone")
        self.assertEqual(rc, 0, out)
        got = subprocess.run(["git", "-C", self.dest, "config", "--get", "opsctl.managed"], capture_output=True,
                             text=True).stdout.strip()
        self.assertEqual(got, "true")
        self.assertNotIn("--clone", [a for c in self.gh_calls for a in c])

    def test_unmarked_clone_is_reported(self):
        real = jobcli._git

        def git(cwd, *args, **kw):
            return (1, "", "config locked") if args[0] == "config" else real(cwd, *args, **kw)
        with mock.patch.object(jobcli, "_git", git):
            self.run_("devops", "--name", "new-repo", "--clone")
        self.assertIn("not marked opsctl.managed: config locked", self.logged()[0])

    def test_unusable_work_root_still_logs_the_repo(self):
        open(os.path.join(self.sd, "code"), "w").close()  # the work root is a file
        rc, out = self.run_("devops", "--name", "new-repo", "--clone")
        self.assertEqual(rc, 0, out)
        self.assert_one_entry("created but not cloned")

    def test_existing_path_is_not_cloned(self):
        os.makedirs(self.dest)
        rc, out = self.run_("devops", "--name", "new-repo", "--clone")
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.creates()), 1)
        self.assertIn("created but not cloned", self.logged()[0])
        self.assertFalse(os.path.exists(os.path.join(self.dest, ".git")))

    def test_clone_failure_keeps_the_repo(self):
        rc, out = self.run_("devops", "--name", "other", "--clone")  # no origin repo "other": the clone fails
        self.assertEqual(rc, 0)
        self.assertEqual(len(self.creates()), 1)
        self.assertIn("created but not cloned", self.logged()[0])

    def test_hub_lane_note(self):
        self.conf["lane"] = "hub"
        rc, out = self.run_("devops", "--name", "new-repo")
        self.assertEqual(rc, 0)
        self.assertIn("hub_repos", out)
        self.assertIn("not changed", self.logged()[0])
        self.assertIn("hub_repos", self.logged()[0])


if __name__ == "__main__":
    unittest.main()
