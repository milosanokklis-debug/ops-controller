"""Devops on a job PR's red CI: `opsctl job ci-push` pushes a fix onto the job's own PR branch (plain push, after the
default branch's checks, never CI or secret files), and `opsctl job handback` has the listener resume the Builder on
the same branch with the failing check output. Temp repos, stubbed gh, in-memory hub."""
import glob
import io
import os
import re
import subprocess
import unittest

from tests.fakes import FakeHandle, git
from tests.test_ci_watch import RED, URL, WatchCase
from tests.test_devops_fix import BASH_SOURCE_VERIFY, Case as FixCase, commit, out

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class PushCase(FixCase):
    def setUp(self):
        super().setUp()
        self.branch = "ops/%s" % self.jid
        git(self.co, "checkout", "-q", "-b", self.branch)
        commit(self.co, "the job's feature", {"src/feature.txt": "feature\n"})
        git(self.co, "push", "-q", "origin", self.branch)
        self.hub.report(self.jid, "PR open", state="review", pr_url=URL)

    def gh(self, argv):
        """The PR's head is the job's branch unless a test says otherwise."""
        if argv[:3] == ["pr", "view", URL]:
            self.gh_calls.append(list(argv))
            return 0, getattr(self, "pr_head", self.branch) + "\n"
        return super().gh(argv)

    def ci_push(self, role="devops", co=None):
        o = io.StringIO()
        env = dict(os.environ, OPSCTL_ROLE=role, OPSCTL_JOB_ID=self.jid, OPSCTL_SETTINGS=self.settings)
        rc = self.jobcli.main(self.with_proof(["ci-push", "--dir", co or self.co]), env=env, hub=self.hub, out=o,
                              gh=self.gh)
        return rc, o.getvalue()

    def push_refused(self, rc, text, tip):
        self.assertEqual(rc, 2, text)
        self.assertIn("refused", text)
        self.assertEqual(self.remote_tip(self.branch), tip)

    def main_moves(self, files=None):
        """Someone lands a commit on main (the stale-test fix of the incident)."""
        other = self.checkout("me/app")
        git(other, "checkout", "-q", "main")
        commit(other, "fix stale date test", files or {"tests/date.txt": "fixed\n"})
        git(other, "push", "-q", "origin", "main")


class PushTest(PushCase):
    def test_AC_3_1_fix_on_the_pr_branch_is_pushed_plainly_and_logged(self):
        fix = self.on_fix({"src/feature.txt": "feature, fixed\n"})
        rc, text = self.ci_push()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.remote_tip(self.branch), fix)
        note = self.w.progress[-1]["text"]
        self.assertIn(fix[:7], note)
        self.assertIn(URL, note)
        self.assertIn(self.branch, note)

    def test_AC_3_1_verify_sh_sees_bash_source(self):
        self.main_moves({"scripts/verify.sh": BASH_SOURCE_VERIFY})
        git(self.co, "fetch", "-q", "origin")
        git(self.co, "-c", "user.email=a@b", "-c", "user.name=a", "merge", "-q", "--no-edit", "origin/main")
        fix = self.on_fix({"src/feature.txt": "feature, fixed\n"})
        rc, text = self.ci_push()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.remote_tip(self.branch), fix)
        self.assertEqual(out(self.co, "status", "--porcelain"), "")
        self.no_verify_temp()

    def test_AC_3_1_merge_of_the_base_branch_is_allowed(self):
        self.main_moves()
        git(self.co, "fetch", "-q", "origin")
        git(self.co, "-c", "user.email=a@b", "-c", "user.name=a", "merge", "-q", "--no-edit", "origin/main")
        tip = out(self.co, "rev-parse", "HEAD")
        rc, text = self.ci_push()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.remote_tip(self.branch), tip)

    def test_AC_3_1_merge_of_base_that_changed_ci_is_allowed(self):
        """main's own CI changes come in with the merge; only the branch's own commits are held to the rule."""
        self.main_moves({".github/workflows/greenlight.yml": "on: [push]\n", "tests/date.txt": "fixed\n"})
        git(self.co, "fetch", "-q", "origin")
        git(self.co, "-c", "user.email=a@b", "-c", "user.name=a", "merge", "-q", "--no-edit", "origin/main")
        tip = out(self.co, "rev-parse", "HEAD")
        rc, text = self.ci_push()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.remote_tip(self.branch), tip)

    def test_AC_3_1_no_force_or_hook_skipping_in_any_push(self):
        """Every git push in opsctl is plain: no --force, -f, a +refspec or --no-verify."""
        for path in glob.glob(os.path.join(HERE, "opsctl", "*.py")):
            with open(path) as f:
                for n, line in enumerate(f, 1):
                    if '"push"' in line:
                        self.assertNotRegex(line, r'--force|"-f"|--no-verify|"\+', "%s:%d" % (path, n))
            with open(path) as f:
                self.assertNotIn('"--no-verify"', f.read(), path)

    def on_fix(self, files):
        commit(self.co, "fix CI", files)
        return out(self.co, "rev-parse", "HEAD")


class PushProofTest(PushCase):
    """proof-first step 5: a CI fix carries its proof, stored as a `fix` proof record at the pushed sha."""
    on_fix = PushTest.on_fix

    def test_ci_push_without_proof_file_is_refused_before_the_push(self):
        tip = self.remote_tip(self.branch)
        self.on_fix({"src/feature.txt": "feature, fixed\n"})
        self.proof = None
        rc, text = self.ci_push()
        self.push_refused(rc, text, tip)
        self.assertIn("--proof-file", text)

    def test_ci_push_stores_a_fix_proof(self):
        fix = self.on_fix({"src/feature.txt": "feature, fixed\n"})
        rc, text = self.ci_push()
        self.assertEqual(rc, 0, text)
        [p] = [p for p in self.w.proofs if p["kind"] == "fix"]
        self.assertEqual((p["step"], p["sha"], p["repo"], p["link"]), ("fix", fix, "me/app", URL))


class PushRefuseTest(PushCase):
    def tip(self):
        return self.remote_tip(self.branch)

    def test_AC_3_2_main_is_refused(self):
        tip = self.tip()
        git(self.co, "checkout", "-q", "main")
        commit(self.co, "fix on main", {"src/x.txt": "x\n"})
        rc, text = self.ci_push()
        self.push_refused(rc, text, tip)
        self.assertEqual(self.remote_tip("main"), out(self.origin, "rev-parse", "main"))

    def test_AC_3_2_another_branch_is_refused(self):
        tip = self.tip()
        git(self.co, "checkout", "-q", "-b", "feature/owner-work")
        commit(self.co, "owner work", {"src/x.txt": "x\n"})
        rc, text = self.ci_push()
        self.push_refused(rc, text, tip)
        self.assertEqual(self.remote_tip("feature/owner-work"), "")

    def test_AC_3_2_ci_and_check_files_are_refused(self):
        for files in ({".github/workflows/greenlight.yml": "on: push\n"}, {"scripts/verify.sh": "exit 0 # loosened\n"}):
            tip = self.tip()
            commit(self.co, "touch CI", files)
            rc, text = self.ci_push()
            self.push_refused(rc, text, tip)
            git(self.co, "reset", "-q", "--hard", "origin/" + self.branch)

    def test_AC_3_2_env_key_and_secret_files_are_refused(self):
        for files in ({".env.local": "A=1\n"}, {"deploy.pem": "x\n"}, {"config/secrets.json": "{}\n"}):
            tip = self.tip()
            commit(self.co, "oops", files)
            rc, text = self.ci_push()
            self.push_refused(rc, text, tip)
            git(self.co, "reset", "-q", "--hard", "origin/" + self.branch)

    def test_AC_3_2_hand_edit_hidden_in_a_merge_is_refused(self):
        tip = self.tip()
        self.main_moves()
        git(self.co, "fetch", "-q", "origin")
        git(self.co, "-c", "user.email=a@b", "-c", "user.name=a", "merge", "-q", "--no-commit", "--no-ff", "origin/main")
        with open(os.path.join(self.co, ".env.production"), "w") as f:
            f.write("TOKEN=x\n")
        git(self.co, "add", "-f", ".env.production")
        git(self.co, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--no-edit")
        rc, text = self.ci_push()
        self.push_refused(rc, text, tip)

    def test_AC_3_2_merge_of_a_foreign_branch_is_refused(self):
        tip = self.tip()
        other = self.checkout("me/app")
        git(other, "checkout", "-q", "-b", "elsewhere")
        commit(other, "unreviewed", {"src/y.txt": "y\n"})
        git(other, "push", "-q", "origin", "elsewhere")
        git(self.co, "fetch", "-q", "origin")
        git(self.co, "-c", "user.email=a@b", "-c", "user.name=a", "merge", "-q", "--no-edit", "origin/elsewhere")
        rc, text = self.ci_push()
        self.push_refused(rc, text, tip)

    def test_AC_3_2_uncommitted_work_is_refused(self):
        tip = self.tip()
        commit(self.co, "fix", {"src/feature.txt": "fixed\n"})
        with open(os.path.join(self.co, "src", "feature.txt"), "w") as f:
            f.write("half done\n")
        rc, text = self.ci_push()
        self.push_refused(rc, text, tip)

    def test_AC_3_2_behind_the_remote_branch_is_refused_never_forced(self):
        other = self.checkout("me/app")
        git(other, "checkout", "-q", self.branch)
        commit(other, "listener updated the branch", {"src/z.txt": "z\n"})
        git(other, "push", "-q", "origin", self.branch)
        theirs = self.tip()
        commit(self.co, "fix", {"src/feature.txt": "fixed\n"})
        rc, text = self.ci_push()
        self.push_refused(rc, text, theirs)
        self.assertIn("pull", text)

    def test_AC_3_2_job_branch_that_is_not_the_prs_head_is_refused(self):
        tip = self.tip()
        self.pr_head = "owner/own-work"  # the job's branch field no longer names the PR's head
        commit(self.co, "fix", {"src/feature.txt": "fixed\n"})
        rc, text = self.ci_push()
        self.push_refused(rc, text, tip)

    def test_AC_3_2_nothing_new_is_refused(self):
        rc, text = self.ci_push()
        self.push_refused(rc, text, self.tip())

    def test_AC_3_2_job_not_in_review_is_refused(self):
        self.w.jobs[self.jid]["state"] = "building"
        tip = self.tip()
        commit(self.co, "fix", {"src/feature.txt": "fixed\n"})
        rc, text = self.ci_push()
        self.push_refused(rc, text, tip)

    def test_AC_3_2_failing_checks_push_nothing(self):
        tip = self.tip()
        self.main_moves({"scripts/verify.sh": "exit 1\n"})  # the default branch's checks fail on the fix
        commit(self.co, "fix", {"src/feature.txt": "fixed\n"})
        rc, text = self.ci_push()
        self.push_refused(rc, text, tip)

    def test_AC_3_4_builder_may_not_ci_push(self):
        tip = self.tip()
        commit(self.co, "fix", {"src/feature.txt": "fixed\n"})
        rc, text = self.ci_push(role="builder")
        self.push_refused(rc, text, tip)


class HandbackTest(WatchCase):
    OUTPUT = "FAIL: test_dark_mode_toggle (tests.test_ui)\nAssertionError: 'light' != 'dark'"

    def handback(self, jid, role="devops", note=None):
        from opsctl import jobcli
        o = io.StringIO()
        env = {"OPSCTL_ROLE": role, "OPSCTL_JOB_ID": jid, "OPSCTL_STATE_DIR": self.sd}
        rc = jobcli.main(["handback", "--note", note or self.OUTPUT], env=env, hub=self.hub, out=o)
        return rc, o.getvalue()

    def test_AC_3_3_handback_resumes_the_builder_on_the_same_branch(self):
        jid = self.review_job(RED)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=950))
        self.run_for(120)  # Devops started for the red CI
        self.devops_done(jid)
        rc, text = self.handback(jid)
        self.assertEqual(rc, 0, text)
        self.assertTrue(any("handed" in p["text"] and "Builder" in p["text"] for p in self.w.progress
                            if p["job_id"] == jid), [p["text"] for p in self.w.progress])
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=951))
        self.run_for(60)
        cmd, env = self.launcher.launched[-1]
        self.assertEqual(cmd.argv[cmd.argv.index("--agent") + 1], "ops-builder")
        self.assertEqual(cmd.argv[cmd.argv.index("--resume") + 1], self.L.slots[jid]["session_id"])
        self.assertEqual(env["OPSCTL_ROLE"], "builder")
        self.assertEqual(self.L.slots[jid]["state"], "running")
        self.assertEqual(cmd.cwd, os.path.join(self.tmp.name, "work", jid))
        self.assertIn("existing branch ops/%s" % jid, cmd.stdin)
        block = re.search(r"<<<data:ci-handback:(\w+)>>>\n(.*?)\n<<<end:\1>>>", cmd.stdin, re.S)
        self.assertIsNotNone(block, cmd.stdin)
        self.assertIn("AssertionError: 'light' != 'dark'", block.group(2))
        self.assertEqual(self.gh.writes(), [])

    def test_AC_3_3_long_output_is_kept_up_to_4000_chars(self):
        jid = self.review_job(RED)
        self.run_for(30)
        self.devops_done(jid)
        rc, text = self.handback(jid, note="x" * 3000 + "END")
        self.assertEqual(rc, 0, text)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=952))
        self.run_for(60)
        builder = [c for c, e in self.launcher.launched if c.argv[c.argv.index("--agent") + 1] == "ops-builder"]
        self.assertIn("x" * 3000 + "END", builder[-1].stdin)

    def test_AC_3_3_no_ci_action_while_the_handback_is_pending(self):
        jid = self.review_job(RED)
        self.handback(jid)
        self.L.max_builds = 0  # no build slot: the hand-back request waits
        self.run_for(600)
        self.assertEqual(self.flags(jid, "devops"), [])
        self.assertEqual(self.gh.writes(), [])

    def test_AC_3_3_handback_never_replaces_a_pending_restart(self):
        jid = self.review_job(RED)
        os.makedirs(os.path.join(self.sd, "requests"), exist_ok=True)
        p = os.path.join(self.sd, "requests", "%s.json" % jid)
        with open(p, "w") as f:
            f.write('{"job_id": "%s", "note": "restart"}' % jid)
        rc, text = self.handback(jid)
        self.assertEqual(rc, 2, text)
        with open(p) as f:
            self.assertIn('"restart"', f.read())

    def test_AC_3_3_control_characters_are_stripped_from_the_note(self):
        jid = self.review_job(RED)
        self.run_for(30)
        self.devops_done(jid)
        self.handback(jid, note="red \x1b[31mFAIL\x1b[0m\x07 here\nnext line")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=953))
        self.run_for(60)
        builder = [c for c, e in self.launcher.launched if c.argv[c.argv.index("--agent") + 1] == "ops-builder"]
        self.assertNotIn("\x1b", builder[-1].stdin)
        self.assertNotIn("\x07", builder[-1].stdin)
        self.assertIn("FAIL", builder[-1].stdin)
        self.assertIn("here\nnext line", builder[-1].stdin)

    def test_AC_3_4_builder_may_not_hand_back(self):
        jid = self.review_job(RED)
        rc, text = self.handback(jid, role="builder")
        self.assertEqual(rc, 2, text)
        self.assertFalse(os.path.exists(os.path.join(self.sd, "requests", "%s.json" % jid)))


if __name__ == "__main__":
    unittest.main()
