"""ops-standalone step 6: a real `opsctl listen` process in a temp HOME with nothing else installed takes an approved
job to PR-opened (review) and stops cleanly. claude, gh, secret-tool and the ops-hub CLI are stubs on PATH; git is
real and clones a local repo (url.insteadOf), so nothing leaves the machine."""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

from tests import fake_hub_cli
from tests.fakes import git
from tests.memhub3 import World

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "sk-ant-oat01-FAKE-E2E-TOKEN"
PR = "https://github.com/me/app/pull/7"

CLAUDE = r'''#!%(py)s
import json, os, subprocess, sys
sys.stdin.read()
sid = sys.argv[sys.argv.index("--session-id") + 1] if "--session-id" in sys.argv else None
rec = {"pid": os.getpid(), "cwd": os.getcwd(), "role": os.environ.get("OPSCTL_ROLE"),
       "token": os.environ.get("CLAUDE_CODE_OAUTH_TOKEN") == %(token)r, "argv": sys.argv[1:]}
with open(%(log)r, "a") as f:
    f.write(json.dumps(rec) + "\n")
if rec["role"] == "builder":
    subprocess.run(["opsctl", "job", "progress", "--text", "issue opened", "--issue-url",
                    "https://github.com/me/app/issues/1"], check=True)
    pr = subprocess.run(["gh", "pr", "create", "--fill"], capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(["opsctl", "job", "review", "--pr", pr], check=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "PR open", "session_id": sid}))
'''

GH = r'''#!/bin/sh
echo "gh $* token=${CLAUDE_CODE_OAUTH_TOKEN:+yes}" >> %(log)s
case "$1 $2" in "pr create") echo %(pr)s ;; esac
'''


def write_exe(path, text):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755)


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.r = self.tmp.name
        self.home = os.path.join(r, "home")
        os.makedirs(os.path.join(self.home, ".config", "opsctl"))
        with open(os.path.join(self.home, ".config", "opsctl", "settings.json"), "w") as f:
            json.dump({"lane": "personal"}, f)
        seed = os.path.join(r, "seed")
        os.makedirs(seed)
        git(seed, "init", "-q", "-b", "main")
        git(seed, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "init")
        self.origin = os.path.join(r, "origin", "app.git")
        git(r, "clone", "-q", "--bare", seed, self.origin)
        self.bin = os.path.join(r, "bin")
        os.makedirs(self.bin)
        self.claude_log, self.gh_log = os.path.join(r, "claude.jsonl"), os.path.join(r, "gh.log")
        self.hub = os.path.join(r, "hub.pickle")
        write_exe(os.path.join(self.bin, "claude"),
                  CLAUDE % {"py": sys.executable, "token": TOKEN, "log": self.claude_log})
        write_exe(os.path.join(self.bin, "gh"), GH % {"log": self.gh_log, "pr": PR})
        write_exe(os.path.join(self.bin, "secret-tool"), "#!/bin/sh\necho %s\n" % TOKEN)
        write_exe(os.path.join(self.bin, "ops-hub"), "#!/bin/sh\nFAKE_HUB=%s exec %s %s \"$@\"\n" % (
            self.hub, sys.executable, os.path.join(ROOT, "tests", "fake_hub_cli.py")))
        os.symlink(os.path.join(ROOT, "bin", "opsctl"), os.path.join(self.bin, "opsctl"))
        w = World(now=time.time())
        self.jid = w.create_job("personal", "me/app", "Dark mode", "Add a dark mode toggle")
        w.jobs[self.jid].update(state="approved", handoff="# Handoff\nAdd the toggle.\n", brief="Add a toggle.",
                                agent="ops-builder", tier="sonnet", reasoning="small")
        fake_hub_cli.save(w, self.hub)
        self.env = {"HOME": self.home, "USER": "alice", "LANG": "C.UTF-8",
                    "PATH": self.bin + os.pathsep + "/usr/bin:/bin", "OPS_HUB_CLI": os.path.join(self.bin, "ops-hub"),
                    "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "url.%s.insteadOf" % self.origin,
                    "GIT_CONFIG_VALUE_0": "https://github.com/me/app.git"}

    def tearDown(self):
        self.tmp.cleanup()

    def job(self):
        return fake_hub_cli.load(self.hub).jobs[self.jid]

    def agents(self):
        if not os.path.exists(self.claude_log):
            return []
        with open(self.claude_log) as f:
            return [json.loads(line) for line in f]

    def test_AC_6_1_AC_6_2_AC_6_3_approved_job_to_pr_then_clean_stop(self):
        listener = subprocess.Popen([sys.executable, "-m", "opsctl", "listen"], cwd=ROOT, env=self.env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            deadline = time.time() + 90
            while time.time() < deadline and self.job()["state"] != "review":
                self.assertIsNone(listener.poll(), "the listener died")
                time.sleep(0.5)
            j = self.job()
            # AC-6.1: the Builder ran in its own worktree under ~/code and the job reached review with the PR
            self.assertEqual(j["state"], "review", j)
            self.assertEqual(j["pr_url"], PR)
            builders = [a for a in self.agents() if a["role"] == "builder"]
            self.assertEqual(len(builders), 1, self.agents())
            wt = os.path.join(self.home, "code", ".wt", "app", self.jid)
            self.assertEqual(os.path.realpath(builders[0]["cwd"]), os.path.realpath(wt))
            self.assertTrue(os.path.isdir(os.path.join(self.home, "code", "app", ".git")))
            # AC-6.3: the token reached claude; opsctl's hub calls (listener and `opsctl job`) never saw it
            self.assertTrue(builders[0]["token"])
            with open(self.hub + ".env") as f:
                self.assertEqual(set(f.read().split()), {"0"}, "the hub CLI saw the Claude token")
            with open(self.gh_log) as f:  # the Builder's own gh call ran (it inherits the agent's env)
                self.assertIn("gh pr create", f.read())
            for _ in range(100):  # the stub Builder exits once the PR is reported
                try:
                    os.kill(builders[0]["pid"], 0)
                except OSError:
                    break
                time.sleep(0.1)
        finally:
            listener.send_signal(signal.SIGTERM)
            try:
                out, _ = listener.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                listener.kill()
                out, _ = listener.communicate()
        # AC-6.2: the listener stops on SIGTERM with exit 0 and leaves no agent process behind
        self.assertEqual(listener.returncode, 0, out)
        self.assertNotIn("Traceback", out)
        for a in self.agents():
            with self.assertRaises(OSError, msg="agent %s still running" % a["pid"]):
                os.kill(a["pid"], 0)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".claude", "plugins")), "nothing installed")


if __name__ == "__main__":
    unittest.main()
