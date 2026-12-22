"""A throwaway copy of the live website for the Taskmaster (opsctl/checksite.py), and the sweep of one left over."""
import json
import os
import subprocess
import unittest
from unittest import mock

from opsctl import checksite
from tests import test_sweep
from tests.fakes import git, tmpdir

IMAGE = "sha256:" + "b" * 64
JOB = "11111111-2222-4333-8444-555555555555"


class SiteTest(unittest.TestCase):
    def setUp(self):
        tmp = tmpdir()
        self.addCleanup(tmp.cleanup)
        self.home = tmp.name
        self.sd = os.path.join(self.home, "state")
        repo = os.path.join(self.home, "code", "personal-planner")
        os.makedirs(os.path.join(repo, "tests", "e2e"))
        os.makedirs(os.path.join(repo, "tests", "fixtures"))
        os.makedirs(os.path.join(self.sd, "update"))
        for p in ("tests/e2e/mock-hub.mjs", "tests/fixtures/hub-admin.ts"):
            with open(os.path.join(repo, p), "w") as f:
                f.write("live\n")
        git(repo, "init", "-q")
        git(repo, "remote", "add", "origin", "https://github.com/me/personal-planner.git")
        git(repo, "add", "-A")
        git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "live")
        self.live = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True,
                                   text=True).stdout.strip()
        self.stamp(self.live)
        self.env = {"HOME": self.home, "PATH": os.environ["PATH"], "GH_TOKEN": "secret-gh", "OPSCTL_CHECK_TOKEN": "secret-check"}
        self.docker, self.left, self.fail, self.container = [], [], None, IMAGE

    def stamp(self, sha):
        with open(os.path.join(self.sd, "update", "installed.json"), "w") as f:
            json.dump({"planner": sha}, f)

    def run_cmd(self, argv, **kw):
        if argv[0] != "docker":
            return subprocess.run(argv, **kw)
        self.docker.append((argv, kw))
        out = {"inspect": self.container, "ps": "\n".join(self.left)}.get(argv[1], "")
        rc = 1 if argv[1] == self.fail or out is None else 0
        return subprocess.CompletedProcess(argv, rc, out or "", "boom" if rc else "")

    def start(self, healthy=lambda url: True):
        return checksite.start(JOB, self.env, self.sd, here=os.path.join(self.home, "code", "ops-controller"),
                               run=self.run_cmd, healthy=healthy)

    def calls(self, *verb):
        return [a for a, _ in self.docker if a[1:1 + len(verb)] == list(verb)]

    def test_runs_the_live_image_on_loopback_with_an_empty_database_and_no_env_file_or_volume(self):
        url = self.start()
        site = self.calls("run")[0]
        port = url.rsplit(":", 1)[1]
        self.assertEqual(url, "http://localhost:" + port)
        self.assertIn(IMAGE, site)
        self.assertEqual(site[site.index("-p") + 1], "127.0.0.1:%s:3000" % port)
        self.assertTrue(site[site.index("--tmpfs") + 1].startswith("/data:"))
        for argv in self.calls():
            self.assertFalse([a for a in argv if a.startswith(("--env-file", "-v", "--volume", "--mount", "--privileged"))])
            self.assertNotIn("secret", " ".join(argv))
        env = dict(site[i + 1].split("=", 1) for i, a in enumerate(site) if a == "-e")
        self.assertEqual((env["DISABLE_SCHEDULER"], env["LOCAL_USER_EMAIL"], env["APP_URL"]),
                         ("1", "taskmaster@example.test", url))
        self.assertEqual(env["OPS_HUB_URL"], "http://127.0.0.1:4010")

    def test_the_test_user_is_added_once_the_copy_answers(self):
        seen = []
        self.start(lambda url: seen.append(self.calls("exec")) or True)
        self.assertEqual(seen, [[]])
        self.assertIn("INSERT INTO users", self.calls("exec")[0][-1])

    def test_the_mock_hub_of_the_live_commit_runs_in_the_copys_own_network(self):
        with open(os.path.join(self.home, "code", "personal-planner", "tests", "e2e", "mock-hub.mjs"), "w") as f:
            f.write("not committed\n")
        self.start()
        hub = self.calls("create")[0]
        site = self.calls("run")[0]
        self.assertEqual(hub[hub.index("--network") + 1], "container:" + site[site.index("--name") + 1])
        self.assertIn(IMAGE, hub)
        archive = next(kw["input"] for a, kw in self.docker if a[1] == "cp")
        self.assertIn(b"tests/e2e/mock-hub.mjs", archive)
        self.assertIn(b"live\n", archive)
        self.assertNotIn(b"not committed", archive)

    def test_stop_and_a_second_start_remove_what_runs(self):
        self.left = ["c1 %s" % JOB, "c2 %s" % JOB]
        checksite.stop(JOB, self.env, self.sd, run=self.run_cmd)
        self.assertEqual(self.calls("rm"), [["docker", "rm", "-f", "-v", "c1", "c2"]])
        self.docker.clear()
        self.start()
        verbs = [a[1] for a, _ in self.docker]
        self.assertLess(verbs.index("rm"), verbs.index("run"))

    def test_a_failed_or_unhealthy_start_leaves_nothing_and_names_the_cause(self):
        self.left = ["c1 %s" % JOB]
        for fail, healthy, want in (("cp", True, "boom"), (None, False, "did not answer")):
            self.docker.clear()
            self.fail = fail
            with mock.patch.object(checksite, "START_WAIT", 0), self.assertRaisesRegex(checksite.SiteError, want):
                self.start(lambda url: healthy)
            self.assertEqual(self.docker[-1][0][1], "rm")

    def test_without_docker_a_live_container_or_its_commit_nothing_starts(self):
        self.container = None
        with self.assertRaisesRegex(checksite.SiteError, "personal-planner-planner-1"):
            self.start()
        self.container = IMAGE
        for stamp in ("failed", None):
            self.stamp(stamp)
            with self.assertRaisesRegex(checksite.SiteError, "which commit"):
                self.start()
        self.assertEqual(self.calls("run"), [])

        def none(argv, **kw):
            raise FileNotFoundError("docker")
        with self.assertRaisesRegex(checksite.SiteError, "docker"):
            checksite.start(JOB, self.env, self.sd, run=none)


class SweepTest(test_sweep.Base):
    """The sweep removes what a dead Taskmaster run left: its website copy (of this instance only) and its folder."""

    def test_only_the_copy_and_the_old_folder_of_a_job_that_is_not_live_go(self):
        seen = []

        def run(argv, **kw):
            seen.append(argv)
            out = "c1 %s\nc2 %s\n" % (test_sweep.DONE, test_sweep.LIVE) if argv[:2] == ["docker", "ps"] else ""
            return subprocess.CompletedProcess(argv, 0 if argv[0] == "docker" else 1, out, "")
        self.tools = run
        old, live = [self.folder(os.path.join(self.sd, "taskmaster", j), 3) for j in (test_sweep.DONE, test_sweep.LIVE)]
        self.sweep()
        self.assertEqual([a for a in seen if a[:2] == ["docker", "rm"]], [["docker", "rm", "-f", "-v", "c1"]])
        self.assertIn("label=opsctl.state=" + self.sd, next(a for a in seen if a[:2] == ["docker", "ps"]))
        self.assertIn("removed site", self.out.getvalue())
        self.assertEqual([os.path.exists(d) for d in (old, live)], [False, True])


if __name__ == "__main__":
    unittest.main()
