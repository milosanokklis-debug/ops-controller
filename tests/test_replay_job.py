"""scripts/replay_job.py: one past job built again by the table launch, cut off from the real hub and GitHub."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(HERE, "scripts", "replay_job.py")
REPO = "milosanokklis-debug/ops-controller"
REAL_JOB = "11111111-2222-3333-4444-555555555555"

STUB = r'''#!/usr/bin/env python3
"""A claude that walks a Builder's hub steps and writes down where it ran."""
import json, os, shutil, subprocess, sys

def sh(cmd):
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    said.append([cmd, p.returncode, p.stdout + p.stderr])
    return p.stdout.strip()

said = []
prompt = sys.stdin.read()
branch = sh("git branch --show-current")
sh("git commit -q --allow-empty -m Start && git push -q -u origin HEAD")
issue = sh("gh issue create --title t --body b")
sh("opsctl job progress --text 'issue opened' --issue-url %s --branch %s" % (issue, branch))
pr = sh("gh pr create --draft --title t --body b")
sh("opsctl job progress --text 'PR opened' --pr-url " + pr)
sh("opsctl job progress --step 1 --of 1 --text done")
sh("opsctl job review --pr " + pr)
sh("gh pr checks %s --watch" % pr)
head = sh("gh pr view %s --json headRefOid -q .headRefOid" % pr)
sh("echo ok > results.txt")
sh("opsctl job qa-request --pr=%s --sha=%s --results-file=results.txt" % (pr, head))
sh("gh repo delete someone/thing --yes")
sh("git ls-remote https://github.com/%s.git" % "octocat/Hello-World")
with open(os.environ["TMPDIR"] + "/seen.json", "w") as f:
    json.dump({"argv": sys.argv[1:], "prompt": prompt, "env": dict(os.environ), "said": said, "head": head,
               "real_head": sh("git rev-parse HEAD"), "origin": sh("git remote get-url origin"),
               "main": sh("git rev-parse origin/main"), "gh": shutil.which("gh"), "hub": shutil.which("ops-hub"),
               "user_mail": sh("git config user.email")}, f)
use = {"input_tokens": 3, "cache_creation_input_tokens": 40, "cache_read_input_tokens": 500, "output_tokens": 7}
for i in (1, 1, 2):
    print(json.dumps({"type": "assistant", "message": {"id": "m%d" % i, "usage": use, "content": []}}))
print(json.dumps({"type": "result", "num_turns": 9, "duration_ms": 120000, "total_cost_usd": 0.5, "usage": use,
                  "permission_denials": [{"tool_name": "Bash", "tool_input": {"command": "git push origin main"}}]}))
'''


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


class ReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        d = cls.d = tmp.name
        src = os.path.join(d, "src")
        os.makedirs(os.path.join(src, "scripts"))
        git(d, "init", "-q", "-b", "main", src)
        with open(os.path.join(src, "scripts", "verify.sh"), "w") as f:
            f.write("exit 3\n")
        git(src, "add", ".")
        git(src, "commit", "-q", "-m", "the parent")
        cls.parent = git(src, "rev-parse", "HEAD")
        git(src, "commit", "-q", "--allow-empty", "-m", "the merged answer")
        cls.answer = git(src, "rev-parse", "HEAD")
        with open(os.path.join(d, "handoff.md"), "w") as f:
            f.write("# Fix the thing\n\n## Goal\nIt works.\n")
        stub = os.path.join(d, "stub")
        os.makedirs(stub)
        with open(os.path.join(stub, "claude"), "w") as f:
            f.write(STUB)
        os.chmod(os.path.join(stub, "claude"), 0o755)
        env = dict(os.environ, PATH=stub + os.pathsep + os.environ["PATH"], GH_TOKEN="ghp_real", GITHUB_TOKEN="ghp_two",
                   CLAUDE_CODE_OAUTH_TOKEN="oauth_real", OPSCTL_JOB_ID=REAL_JOB, OPSCTL_ROLE="builder",
                   OPSCTL_STATE_DIR="/nowhere/state", OPSCTL_INSTANCE="hub", OPS_HUB_CLI="/nowhere/ops-hub",
                   SSH_AUTH_SOCK="/nowhere/ssh")
        cls.out = os.path.join(d, "result.json")
        cls.p = subprocess.run([sys.executable, SCRIPT, "--handoff", os.path.join(d, "handoff.md"), "--commit", cls.parent,
                                "--agent", "ops-builder", "--tier", "sonnet", "--mode", "light", "--source", src,
                                "--root", os.path.join(d, "root"), "--out", cls.out],
                               env=env, capture_output=True, text=True, timeout=120)
        if cls.p.returncode:
            raise AssertionError(cls.p.stdout + cls.p.stderr)
        with open(cls.out) as f:
            cls.result = json.load(f)
        with open(os.path.join(cls.result["tmp"], "seen.json")) as f:
            cls.seen = json.load(f)

    def said(self, start):
        return next((rc, text) for cmd, rc, text in self.seen["said"] if cmd.startswith(start))

    def test_c04322e9_no_token_and_no_real_job_id_reach_the_session(self):
        env = self.seen["env"]
        self.assertEqual([k for k in env if "TOKEN" in k and "MAX_OUTPUT" not in k], [])
        self.assertNotIn(REAL_JOB, json.dumps(self.seen))
        self.assertNotIn("SSH_AUTH_SOCK", env)
        self.assertNotIn("OPSCTL_INSTANCE", env)
        self.assertTrue(env["OPSCTL_STATE_DIR"].startswith(self.d))

    def test_c04322e9_origin_is_local_and_holds_only_the_parent(self):
        self.assertTrue(self.seen["origin"].startswith(self.d), self.seen["origin"])
        self.assertEqual(self.seen["main"], self.parent)
        p = subprocess.run(["git", "cat-file", "-e", self.answer], cwd=self.seen["origin"], capture_output=True)
        self.assertNotEqual(p.returncode, 0)

    def test_c04322e9_git_reaches_no_other_host(self):
        rc, text = self.said("git ls-remote")
        self.assertNotEqual(rc, 0)
        self.assertIn("not allowed", text)

    def test_c04322e9_gh_and_the_hub_client_are_the_fakes(self):
        fakes = os.path.join(self.d, "root", "fakes")
        self.assertEqual(self.seen["gh"], os.path.join(fakes, "gh"))
        self.assertEqual(self.seen["hub"], os.path.join(fakes, "ops-hub"))
        self.assertEqual(self.seen["env"]["OPS_HUB_CLI"], os.path.join(fakes, "ops-hub"))
        self.assertNotEqual(self.said("gh repo delete")[0], 0)

    def test_c04322e9_the_session_is_the_table_launch(self):
        self.assertNotIn("--agent", self.seen["argv"])
        self.assertEqual(self.seen["argv"][self.seen["argv"].index("--model") + 1], "sonnet")
        self.assertIn("opsctl docs builder", self.seen["prompt"])
        self.assertIn("It works.", self.seen["prompt"])

    def test_c04322e9_the_hub_steps_work_up_to_qa(self):
        failed = [s for s in self.seen["said"] if s[1] and not s[0].startswith(("gh repo delete", "git ls-remote"))]
        self.assertEqual(failed, [])
        self.assertEqual(self.seen["head"], self.seen["real_head"])

    def test_c04322e9_the_result_holds_the_numbers(self):
        r = self.result
        self.assertEqual(r["verify_exit"], 3)
        self.assertEqual((r["turns"], r["minutes"], r["cost_usd"]), (9, 2.0, 0.5))
        self.assertEqual(r["first_turn_tokens"], 543)
        self.assertEqual(r["tokens"], {"input": 3, "cache_write": 40, "cache_read": 500, "output": 7})
        self.assertEqual(r["refused"], ["Bash: git push origin main"])
        self.assertEqual(r["hub_steps"], ["issue opened", "PR opened", "step 1 of 1", "review", "qa requested"])


if __name__ == "__main__":
    unittest.main()
