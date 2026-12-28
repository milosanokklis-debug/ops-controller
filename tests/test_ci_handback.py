"""Devops on a job PR's red CI: `opsctl job ci-push` pushes a fix onto the job's own PR branch (plain push, after the
default branch's checks, never CI or secret files), and `opsctl job handback` has the listener resume the Builder on
the same branch with the failing check output. Temp repos, stubbed gh, in-memory hub."""
import glob
import io
import os
import re
import subprocess
import unittest

from tests.fakes import FakeHandle, agent_of, git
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
        """Every git push in opsctl is plain: no --force, -f, a +refspec or --no-verify. The two exceptions
        are what the owner approves on the site, each a lease on the tip he was shown with the ref named: the branch
        repair and the deletion of one ref."""
        repair = 'c.git("push", "-q", "--force-with-lease=%s:%s" % (ref, tip), "origin", "%s:%s" % (target, ref))'
        deletion = 'c.git("push", "-q", "--porcelain", "--force-with-lease=%s:%s" % (ref, tip), "origin", ":" + ref)'
        approved = {"branch_repair.py": repair, "ref_delete.py": deletion}
        for name, push in approved.items():
            with open(os.path.join(HERE, "opsctl", name)) as f:
                self.assertEqual(f.read().count(push), 1, name)
        for path in glob.glob(os.path.join(HERE, "opsctl", "*.py")):
            with open(path) as f:
                for n, line in enumerate(f, 1):
                    if '"push"' in line and approved.get(os.path.basename(path), "\n\n") not in line:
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


class PushRelatedTest(PushCase):
    """Job f2563334: ci-push takes the checkout of any of a multi-repo job's PRs, one per repo."""
    LIB = "https://github.com/me/lib/pull/3"

    def setUp(self):
        super().setUp()
        app_origin = self.origin
        self.lib_origin = os.path.join(self.tmp.name, "origin", "me", "lib.git")
        git(self.tmp.name, "clone", "-q", "--bare", app_origin, self.lib_origin)
        self.origin = self.lib_origin
        self.lib = self.checkout("me/lib")
        git(self.lib, "checkout", "-q", self.branch)
        self.origin = app_origin
        self.w.multi_repo = True
        self.w.jobs[self.jid].update(related_repos=["me/lib"], pr_urls=[URL, self.LIB])
        self.lib_head = self.branch

    def gh(self, argv):
        if argv[:3] == ["pr", "view", self.LIB]:
            self.gh_calls.append(list(argv))
            return 0, self.lib_head + "\n"
        return super().gh(argv)

    def fix_in(self, co):
        commit(co, "fix CI", {"src/feature.txt": "feature, fixed\n"})
        return out(co, "rev-parse", "HEAD")

    def lib_tip(self):
        return out(self.lib_origin, "rev-parse", self.branch)

    def assert_pushed_to_lib(self):
        fix = self.fix_in(self.lib)
        rc, text = self.ci_push(co=self.lib)
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.lib_tip(), fix)
        [p] = [p for p in self.w.proofs if p["kind"] == "fix"]
        self.assertEqual((p["sha"], p["repo"], p["link"]), (fix, "me/lib", self.LIB))
        self.assertIn(self.LIB, self.w.progress[-1]["text"])

    def assert_lib_refused(self):
        tip = self.lib_tip()
        self.fix_in(self.lib)
        rc, text = self.ci_push(co=self.lib)
        self.assertEqual(rc, 2, text)
        self.assertIn("refused", text)
        self.assertEqual(self.lib_tip(), tip)
        self.assertEqual(self.w.proofs, [])
        return text

    def test_f2563334_related_repo_pr_is_pushed_and_named(self):
        self.assert_pushed_to_lib()

    def test_f2563334_pr_url_repo_still_pushes_to_its_own_pr(self):
        self.w.jobs[self.jid]["pr_url"] = self.LIB
        fix = self.fix_in(self.co)
        rc, text = self.ci_push()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.remote_tip(self.branch), fix)
        self.assertIn(URL, self.w.progress[-1]["text"])

    def test_f2563334_pr_urls_only_in_progress_count(self):
        del self.w.jobs[self.jid]["pr_urls"]
        self.hub.progress(self.jid, "PRs", pr_urls=[URL, self.LIB])
        self.assert_pushed_to_lib()

    def test_f2563334_job_repo_without_a_recorded_pr_is_refused(self):
        self.w.jobs[self.jid]["pr_urls"] = [URL]
        text = self.assert_lib_refused()
        self.assertIn("me/lib", text)
        self.assertIn("me/app", text)

    def test_f2563334_recorded_pr_outside_the_jobs_repos_is_refused(self):
        self.w.jobs[self.jid]["related_repos"] = []
        self.assert_lib_refused()

    def test_f2563334_second_pr_with_another_head_is_refused(self):
        self.lib_head = "owner/own-work"
        self.assertIn("owner/own-work", self.assert_lib_refused())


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
        self.assertEqual(agent_of(cmd), "ops-builder")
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
        builder = [c for c, e in self.launcher.launched if agent_of(c) == "ops-builder"]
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
        builder = [c for c, e in self.launcher.launched if agent_of(c) == "ops-builder"]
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
