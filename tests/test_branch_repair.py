"""Hub v3.110: `opsctl branch-repair` moves a job's own branch back to the commit the owner approved, and nothing else."""
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from opsctl import agents, settings
from opsctl.hub import CliHub, HubError
from tests.fakes import FakeHandle
from tests.test_connections_report import Case as ListenerCase

try:
    from opsctl import branch_repair
except ImportError:  # red: the module does not exist yet
    branch_repair = None

REPO, JOB = "me/app", "11111111-2222-4333-8444-555555555555"
BRANCH = "ops/" + JOB
# Stands in for gh: `pr list` answers with prs.json; race.sh runs then, between the checks and the push.
FAKE_GH = """#!%s
import os, subprocess, sys
here = os.path.dirname(os.path.abspath(__file__))
assert sys.argv[1:3] == ["pr", "list"], sys.argv
race = os.path.join(here, "race.sh")
if os.path.exists(race):
    subprocess.run(["sh", race], check=True)
path = os.path.join(here, "prs.json")
sys.stdout.write(open(path).read() if os.path.exists(path) else "[]")
sys.exit(1 if os.path.exists(os.path.join(here, "gh-down")) else 0)
""" % sys.executable


class FakeHub:
    """Holds one request, as the hub shows it to its device; error: what the result call answers."""

    def __init__(self, request, error=None):
        self.request, self.results, self.error = request, [], error

    def branch_repair(self, rid):
        if isinstance(self.request, Exception):
            raise self.request
        return self.request

    def branch_repair_result(self, rid, state, note):
        if self.error:
            raise self.error
        self.results.append((rid, state, note))


class RepairCase(unittest.TestCase):
    """main: m1 - m2 - m3; the job's branch from m2: m2 - one - two - three. Another branch stands next to it."""

    def setUp(self):
        self.assertIsNotNone(branch_repair, "opsctl.branch_repair is missing")
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.bin, self.remote, self.work, self.tmp = (os.path.join(self.dir, d) for d in ("bin", "remote.git", "work", "tmp"))
        os.makedirs(self.bin)
        os.makedirs(self.tmp)
        p = mock.patch.object(tempfile, "tempdir", self.tmp)
        p.start()
        self.addCleanup(p.stop)
        with open(os.path.join(self.bin, "gh"), "w") as f:
            f.write(FAKE_GH)
        os.chmod(os.path.join(self.bin, "gh"), stat.S_IRWXU)
        self.env = {"PATH": self.bin + ":" + os.environ["PATH"], "HOME": self.dir, "GIT_CONFIG_NOSYSTEM": "1",
                    "OPSCTL_STATE_DIR": os.path.join(self.dir, "state"), "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.org",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.org"}
        os.makedirs(self.env["OPSCTL_STATE_DIR"])
        settings.save(self.env, lane="hub")
        self.git("init", "-q", "--bare", "-b", "main", self.remote, cwd=self.dir)
        self.git("clone", "-q", self.remote, self.work, cwd=self.dir)
        self.git("checkout", "-q", "-b", "main")
        self.m1, self.m2 = self.commit("m1"), self.commit("m2")
        self.git("checkout", "-q", "-b", BRANCH)
        self.one, self.two, self.three = self.commit("one"), self.commit("two"), self.commit("three")
        self.git("checkout", "-q", "main")
        self.commit("m3")
        self.git("branch", "other", self.two)
        self.git("push", "-q", "origin", "main", BRANCH, "other")

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.work, env=self.env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, subject):
        self.git("commit", "-q", "--allow-empty", "-m", subject)
        return self.git("rev-parse", "HEAD")

    def refs(self):
        return dict(reversed(line.split()) for line in self.git("--git-dir", self.remote, "show-ref").splitlines())

    def facts(self, **over):
        f = {"id": "r1", "state": "running", "command_id": "c1", "job_id": JOB, "repo": REPO, "tip": self.three, "target": self.one,
             "commits": [{"sha": self.three, "subject": "three"}, {"sha": self.two, "subject": "two"}]}
        return dict(f, **over)

    def main(self, hub, command="c1"):
        self.err = io.StringIO()
        return branch_repair.main(["--command", command, "--repair", "r1"], env=self.env, hub=hub, err=self.err, url=lambda repo: self.remote)

    def go(self, **over):
        """(state, note) the hub got."""
        hub = FakeHub(self.facts(**over))
        rc = self.main(hub)
        self.assertEqual(os.listdir(self.tmp), [], "a clone was left behind")
        (rid, state, note), = hub.results
        self.assertEqual((rid, rc), ("r1", 0 if state == "done" else 1))
        return state, note

    def refused(self, state, says, **over):
        before = self.refs()
        got = self.go(**over)
        self.assertEqual(got[0], state, got)
        self.assertIn(says, got[1])
        self.assertEqual(self.refs(), before)


class RepairTest(RepairCase):
    def test_the_approved_move_changes_one_ref_only(self):
        before = self.refs()
        state, note = self.go()
        self.assertEqual(state, "done", note)
        self.assertIn(self.one[:12], note)
        self.assertNotIn("[redacted]", note)
        self.assertEqual(self.refs(), dict(before, **{"refs/heads/" + BRANCH: self.one}))
        self.assertEqual(self.go()[0], "done", "a second run after a lost answer finds the branch there")

    def test_back_to_where_the_branch_left_main(self):
        shown = [{"sha": s, "subject": t} for s, t in ((self.three, "three"), (self.two, "two"), (self.one, "one"))]
        self.assertEqual(self.go(target=self.m2, commits=shown)[0], "done")
        self.assertEqual(self.refs()["refs/heads/" + BRANCH], self.m2)

    def test_an_odd_subject_adds_no_row_and_no_crash(self):
        self.git("checkout", "-q", BRANCH)
        tree, parent = self.git("rev-parse", "HEAD^{tree}"), self.three
        raw = "tree %s\nparent %s\nauthor t <t@example.org> 0 +0000\ncommitter t <t@example.org> 0 +0000\n\n" % (tree, parent)
        tip = subprocess.run(["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=self.work, env=self.env, check=True, capture_output=True,
                             input=raw.encode() + "a\u2028b\rc ".encode() + b"\xff\n").stdout.decode().strip()
        self.git("push", "-q", "origin", "%s:refs/heads/%s" % (tip, BRANCH))
        with branch_repair.clone(REPO, self.env, lambda repo: self.remote) as c:
            commits = branch_repair.plan(c, BRANCH, self.three)[2]
        self.assertEqual([x["sha"] for x in commits], [tip])
        self.assertTrue(commits[0]["subject"].startswith("abc "), commits)

    def test_a_moved_tip_changes_nothing(self):
        self.git("checkout", "-q", BRANCH)
        new = self.commit("four")
        self.git("push", "-q", "origin", BRANCH)
        self.refused("outdated", new[:12])
        self.git("push", "-q", "origin", ":refs/heads/" + BRANCH)
        self.refused("outdated", "is gone")

    def test_a_tip_that_moves_between_the_check_and_the_push_changes_nothing(self):
        with open(os.path.join(self.bin, "race.sh"), "w") as f:
            f.write("git --git-dir '%s' update-ref 'refs/heads/%s' %s\n" % (self.remote, BRANCH, self.two))
        state, note = self.go()
        self.assertEqual((state, self.refs()["refs/heads/" + BRANCH]), ("outdated", self.two), note)

    def test_a_target_outside_the_branch_is_refused(self):
        main = self.refs()["refs/heads/main"]
        self.refused("failed", "not a commit of", target=main)
        self.refused("failed", "not a commit of", target="f" * 40)
        shown = [{"sha": s, "subject": t} for s, t in ((self.three, "three"), (self.two, "two"), (self.one, "one"), (self.m2, "m2"))]
        self.refused("failed", "older than", target=self.m1, commits=shown)

    def test_other_commits_than_the_shown_ones_are_refused(self):
        good = self.facts()["commits"]
        for shown in (good[:1], good + [{"sha": self.one, "subject": "one"}], [good[0], dict(good[1], subject="harmless")]):
            self.refused("failed", "not the ones shown", commits=shown)

    def test_a_merged_pr_or_an_unknown_one_is_refused(self):
        pr = {"url": "https://github.com/%s/pull/7" % REPO, "state": "MERGED", "headRefName": BRANCH, "headRefOid": self.two,
              "isCrossRepository": False, "mergedAt": "2026-12-01T00:00:00Z"}
        with open(os.path.join(self.bin, "prs.json"), "w") as f:
            json.dump([pr], f)
        self.refused("failed", "PR #7")
        with open(os.path.join(self.bin, "prs.json"), "w") as f:
            json.dump([dict(pr, state="OPEN")], f)
        open(os.path.join(self.bin, "gh-down"), "w").close()
        self.refused("failed", "cannot list")
        os.remove(os.path.join(self.bin, "gh-down"))
        self.assertEqual(self.go()[0], "done")

    def test_the_branch_comes_from_the_job_id_only(self):
        self.refused("failed", "bad job id", job_id="../main")
        self.assertEqual(self.go(branch="main")[0], "done")
        self.assertEqual(self.refs()["refs/heads/" + BRANCH], self.one)

    def test_a_refused_push_is_a_failure_with_its_reason(self):
        hook = os.path.join(self.remote, "hooks", "pre-receive")
        with open(hook, "w") as f:
            f.write("#!/bin/sh\necho protected branch >&2\nexit 1\n")
        os.chmod(hook, stat.S_IRWXU)
        self.refused("failed", "protected branch")

    def test_a_hub_that_ended_the_request_is_no_crash(self):
        self.assertEqual(self.main(FakeHub(self.facts(), HubError("over", 409))), 1)

    def test_only_a_request_the_owner_approved_for_this_command_moves_the_branch(self):
        before = self.refs()
        asked = [self.facts(state=x) for x in ("open", "declined", "done", "failed", "outdated", None)]
        asked += [self.facts(command_id=x) for x in ("c2", None)] + [self.facts(id="r2"), None, [], {}]
        asked += [HubError("404 not_found", 404), HubError("403 forbidden", 403), HubError("no answer")]
        for request in asked:
            with self.subTest(request=str(request)[:60]):
                hub = FakeHub(request)
                self.assertEqual(self.main(hub), 1)
                self.assertEqual((self.refs(), hub.results), (before, []))
                self.assertIn("nothing pushed", self.err.getvalue())

    def test_facts_on_stdin_count_for_nothing(self):
        before = self.refs()
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(self.facts()))):
            self.assertEqual(self.main(FakeHub(HubError("404 not_found", 404))), 1)
        self.assertEqual(self.refs(), before)

    def test_no_agent_may_run_the_child(self):
        self.assertIn("Bash(*opsctl branch-repair*)", agents.secret_deny({}))

    def test_the_request_is_read_from_the_hub(self):
        hub = CliHub(cli="ops-hub", env={})
        with mock.patch.object(hub, "_ok", return_value=(200, {"id": "r1"})) as ok:
            self.assertEqual(hub.branch_repair("r1"), {"id": "r1"})
        ok.assert_called_once_with("GET", "/branch-repairs/r1")


class ListenerTest(ListenerCase):
    def test_the_command_starts_its_child_with_the_id_of_the_request(self):
        c = self.w.create_commands(["d1"], kind="branch_repair")[0]
        self.w.commands[0]["branch_repair"] = {"id": "r1", "repo": REPO}
        self.launcher.add(FakeHandle(rc=0), FakeHandle(rc=0))
        self.run_for(180)
        (cmd,) = [x for x, _ in self.launcher.launched if "branch-repair" in x.argv]
        self.assertEqual(cmd.argv[cmd.argv.index("branch-repair"):], ["branch-repair", "--command", c["id"], "--repair", "r1"])
        self.assertEqual(cmd.stdin, "")
        self.assertIsNone(self.L.login_handle)


if __name__ == "__main__":
    unittest.main()
