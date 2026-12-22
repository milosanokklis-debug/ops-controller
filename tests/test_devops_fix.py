"""Devops repo fixes: `opsctl job fix-pr` pushes a fix only from a devops/<topic> branch of one of the owner's repos,
after the repo's checks, never force, never with secret or permission files, then opens the PR with auto-merge."""
import glob
import io
import json
import os
import subprocess
import unittest
from unittest import mock

from tests.fakes import git, tmpdir
from tests.memhub3 import World

URL = "https://github.com/me/app/pull/9"
PROOF = [{"kind": "cmd", "command": "bash scripts/verify.sh", "exit": 0, "excerpt": "ok"}]


def out(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True).stdout.strip()


def commit(cwd, msg, files=None):
    for name, text in (files or {}).items():
        p = os.path.join(cwd, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)
        git(cwd, "add", "-f", "--", name)  # -f: a global gitignore may hide settings.local.json
    git(cwd, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", msg)


BASH_SOURCE_VERIFY = ('set -euo pipefail\nroot="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"\n'
                      'test -f "$root/README.md"\n')


class Case(unittest.TestCase):
    def setUp(self):
        from opsctl import jobcli
        self.jobcli = jobcli
        self.tmp = tmpdir()
        r = self.tmp.name
        self.w = World()
        self.hub = self.w.device("d1", "personal")
        self.jid = self.w.create_job("personal", "me/app", "t", "p")
        self.w.jobs[self.jid]["state"] = "approved"
        self.hub.claim_stage("approved")
        self.settings = os.path.join(r, "settings.json")
        with open(self.settings, "w") as f:
            json.dump({"lane": "personal", "github": {"default": "me", "accounts": {}}}, f)
        self.origin = os.path.join(r, "origin", "me", "app.git")
        seed = os.path.join(r, "seed")
        os.makedirs(seed)
        git(seed, "init", "-q", "-b", "main")
        commit(seed, "init", {"scripts/verify.sh": "exit 0\n", "README.md": "x\n"})
        os.makedirs(os.path.dirname(self.origin))
        git(r, "clone", "-q", "--bare", seed, self.origin)
        self.co = self.checkout("me/app")
        self.gh_calls = []
        self.proof = os.path.join(r, "proof.json")
        with open(self.proof, "w") as f:
            json.dump(PROOF, f)

    def with_proof(self, argv):
        return argv + ["--proof-file", self.proof] if self.proof and "--proof-file" not in argv else argv

    def tearDown(self):
        self.tmp.cleanup()

    def checkout(self, repo):
        """A clone whose origin reads https://github.com/<repo>.git; git's insteadOf sends it to the local bare."""
        co = os.path.join(self.tmp.name, "co-%s-%d" % (repo.replace("/", "-"), len(os.listdir(self.tmp.name))))
        git(self.tmp.name, "clone", "-q", self.origin, co)
        git(co, "remote", "set-url", "origin", "https://github.com/%s.git" % repo)
        git(co, "config", "url.%s.insteadOf" % self.origin, "https://github.com/%s.git" % repo)
        return co

    def gh(self, argv):
        self.gh_calls.append(list(argv))
        if argv[:2] == ["pr", "create"]:
            return 0, URL + "\n"
        if argv[:2] == ["pr", "view"]:
            return 1, ""
        return 0, ""

    def fix_pr(self, role="devops", co=None, *extra):
        o = io.StringIO()
        env = dict(os.environ, OPSCTL_ROLE=role, OPSCTL_JOB_ID=self.jid, OPSCTL_SETTINGS=self.settings)
        rc = self.jobcli.main(self.with_proof(["fix-pr", "--dir", co or self.co, "--title", "Fix CI"] + list(extra)), env=env,
                              hub=self.hub, out=o, gh=self.gh)
        return rc, o.getvalue()

    def on_branch(self, b, files=None, co=None):
        co = co or self.co
        git(co, "checkout", "-q", "-b", b)
        commit(co, "fix", files or {"src/fix.txt": "fixed\n"})
        return out(co, "rev-parse", "HEAD")

    def remote_tip(self, b):
        return out(self.origin, "rev-parse", "--verify", "-q", "refs/heads/" + b)

    def no_verify_temp(self, co=None):
        self.assertEqual(glob.glob(os.path.join(co or self.co, "scripts", ".opsctl-verify-*")), [])

    def refused(self, rc, text):
        self.assertEqual(rc, 2, text)
        self.assertIn("refused", text)
        self.assertEqual(out(self.origin, "for-each-ref", "--format=%(refname)", "refs/heads"), "refs/heads/main")
        self.assertEqual([c for c in self.gh_calls if c[:2] in (["pr", "create"], ["pr", "merge"])], [])


class FlowTest(Case):
    def test_AC_3_1_branch_pushed_pr_opened_auto_merge_on_logged(self):
        tip = self.on_branch("devops/fix-ci")
        rc, text = self.fix_pr()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.remote_tip("devops/fix-ci"), tip)
        create = next(c for c in self.gh_calls if c[:2] == ["pr", "create"])
        self.assertEqual(create[create.index("--head") + 1], "devops/fix-ci")
        self.assertEqual(create[create.index("--base") + 1], "main")
        self.assertIn(["pr", "merge", "-R", "me/app", URL, "--auto", "--squash"], self.gh_calls)
        self.assertIn(URL, self.w.progress[-1]["text"])
        self.assertIn(URL, text)

    def test_AC_3_1_never_force_pushes(self):
        self.on_branch("devops/fix-ci")
        other = self.checkout("me/app")
        theirs = self.on_branch("devops/fix-ci", {"src/other.txt": "x\n"}, co=other)
        git(other, "push", "-q", "origin", "devops/fix-ci")
        rc, text = self.fix_pr()
        self.assertNotEqual(rc, 0, text)
        self.assertEqual(self.remote_tip("devops/fix-ci"), theirs)
        self.assertNotIn(["pr", "merge", "-R", "me/app", URL, "--auto", "--squash"], self.gh_calls)


class FixProofTest(Case):
    """proof-first step 5: a Devops fix carries the proof that it works, stored as a `fix` proof record."""
    def test_fix_pr_without_proof_file_is_refused_before_any_push(self):
        self.on_branch("devops/fix-ci")
        self.proof = None
        rc, text = self.fix_pr()
        self.refused(rc, text)
        self.assertIn("--proof-file", text)
        self.assertEqual(self.w.proofs, [])

    def test_fix_pr_stores_a_fix_proof_at_the_pushed_sha(self):
        tip = self.on_branch("devops/fix-ci")
        rc, text = self.fix_pr()
        self.assertEqual(rc, 0, text)
        [p] = self.w.proofs
        self.assertEqual((p["kind"], p["step"], p["sha"], p["repo"]), ("fix", "fix", tip, "me/app"))
        self.assertEqual(json.loads(p["excerpt"]), PROOF)

    def proof_comment(self):
        [c] = [c for c in self.gh_calls if c[:2] == ["pr", "comment"]]
        self.assertEqual(c[2], URL)
        return json.loads(c[c.index("--body") + 1].split("Proof: ", 1)[1])

    def test_fix_pr_on_a_job_outside_building_and_review_pushes_with_the_proof_on_the_pr(self):
        self.w.jobs[self.jid]["state"] = "approved"
        tip = self.on_branch("devops/fix-ci")
        rc, text = self.fix_pr()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.remote_tip("devops/fix-ci"), tip)
        self.assertEqual(self.w.proofs, [])
        self.assertEqual(self.proof_comment(), PROOF)

    def test_fix_pr_reusing_an_open_pr_outside_building_and_review_keeps_the_proof(self):
        self.w.jobs[self.jid]["state"] = "approved"
        gh = self.gh
        self.gh = lambda argv: (0, URL + "\n") if argv[:2] == ["pr", "list"] else gh(argv)
        self.on_branch("devops/fix-ci")
        rc, text = self.fix_pr()
        self.assertEqual(rc, 0, text)
        self.assertFalse(any(c[:2] == ["pr", "create"] for c in self.gh_calls))
        self.assertEqual(self.proof_comment(), PROOF)


class RefuseTest(Case):
    def test_4373de1a_fix_pr_refuses_the_installed_controller(self):
        home = os.path.join(self.tmp.name, "home")
        units = os.path.join(home, ".config", "systemd", "user")
        os.makedirs(units)
        with open(os.path.join(units, "opsctl-listen.service"), "w") as f:
            f.write("[Service]\nExecStart=%s/bin/opsctl listen\n" % self.co)
        self.on_branch("devops/fix-ci")
        other = self.checkout("me/app")
        with mock.patch.dict(os.environ, {"HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config")}):
            rc, text = self.fix_pr()
            self.refused(rc, text)
            self.assertIn("installed", text)
            self.assertIn("switch", text)
            git(other, "fetch", "-q", self.co, "devops/fix-ci:devops/fix-ci")
            git(other, "checkout", "-q", "devops/fix-ci")
            rc, text = self.fix_pr(co=other)
        self.assertEqual(rc, 0, text)

    def test_AC_3_2_main_or_another_branch_is_refused(self):
        commit(self.co, "on main", {"src/fix.txt": "x\n"})
        self.refused(*self.fix_pr())
        git(self.co, "checkout", "-q", "-b", "feature/x")
        self.refused(*self.fix_pr())
        git(self.co, "checkout", "-q", "-b", "devops")
        self.refused(*self.fix_pr())

    def test_AC_3_2_nothing_to_push_or_uncommitted_work_is_refused(self):
        git(self.co, "checkout", "-q", "-b", "devops/empty")
        self.refused(*self.fix_pr())
        commit(self.co, "fix", {"src/a.txt": "a\n"})
        with open(os.path.join(self.co, "src", "a.txt"), "w") as f:
            f.write("changed, not committed\n")
        self.refused(*self.fix_pr())

    def test_AC_3_3_secret_or_permission_files_are_refused(self):
        for i, name in enumerate((".env", "app/.env.production", "certs/site.pem", "deploy.key",
                                  ".claude/settings.json", "sub/.claude/settings.local.json")):
            git(self.co, "checkout", "-q", "main")
            git(self.co, "checkout", "-q", "-b", "devops/t%d" % i)
            commit(self.co, "fix", {"src/ok.txt": "ok\n", name: "x\n"})
            rc, text = self.fix_pr()
            self.refused(rc, text)
            self.assertIn(name, text)

    def test_AC_3_4_failing_checks_are_refused(self):
        main = self.checkout("me/app")
        commit(main, "checks", {"scripts/verify.sh": "echo boom; grep -q good src/fix.txt\n"})
        git(main, "push", "-q", "origin", "main")
        git(self.co, "pull", "-q", "--ff-only")
        self.on_branch("devops/fix-ci", {"src/fix.txt": "bad\n"})
        rc, text = self.fix_pr()
        self.refused(rc, text)
        self.assertIn("verify", text)
        self.no_verify_temp()

    def test_AC_3_4_verify_sh_sees_bash_source(self):
        main = self.checkout("me/app")
        commit(main, "checks", {"scripts/verify.sh": BASH_SOURCE_VERIFY})
        git(main, "push", "-q", "origin", "main")
        git(self.co, "pull", "-q", "--ff-only")
        tip = self.on_branch("devops/fix-ci")
        rc, text = self.fix_pr()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.remote_tip("devops/fix-ci"), tip)
        self.assertEqual(out(self.co, "status", "--porcelain"), "")
        self.no_verify_temp()

    def test_263bf224_verify_gets_short_tmpdir(self):
        main = self.checkout("me/app")
        seen = os.path.join(self.tmp.name, "seen")
        commit(main, "checks", {"scripts/verify.sh": 'printf %%s "$TMPDIR" > %s\n' % seen})
        git(main, "push", "-q", "origin", "main")
        git(self.co, "pull", "-q", "--ff-only")
        self.on_branch("devops/fix-ci")
        long_tmp = os.path.join(self.tmp.name, "t" * 120)
        os.makedirs(long_tmp)
        with mock.patch.dict(os.environ, {"TMPDIR": long_tmp}):
            rc, text = self.fix_pr()
        self.assertEqual(rc, 0, text)
        got = open(seen).read()
        self.assertTrue(got.startswith("/tmp/"), got)
        self.assertLess(len(got), 40)
        self.assertFalse(os.path.exists(got))

    def test_AC_3_5_repo_outside_the_owners_accounts_is_refused(self):
        co = self.checkout("stranger/app")
        self.on_branch("devops/fix-ci", co=co)
        self.refused(*self.fix_pr(co=co))

    def test_AC_3_5_mapped_account_owner_is_allowed(self):
        with open(self.settings, "w") as f:
            json.dump({"lane": "personal", "github": {"default": None, "accounts": {"me/*": "me"}}}, f)
        self.on_branch("devops/fix-ci")
        rc, text = self.fix_pr()
        self.assertEqual(rc, 0, text)

    def test_AC_3_6_only_devops_may_run_it(self):
        self.on_branch("devops/fix-ci")
        for role in ("builder", "steven", "qualifier"):
            self.refused(*self.fix_pr(role))


class HardenTest(Case):
    def test_AC_3_1_every_pr_call_names_the_repo(self):
        self.on_branch("devops/fix-ci")
        rc, text = self.fix_pr()
        self.assertEqual(rc, 0, text)
        self.assertTrue(self.gh_calls)
        for c in self.gh_calls:
            self.assertEqual(c[c.index("-R") + 1], "me/app", c)

    def test_AC_3_3_protected_file_anywhere_in_the_history_is_refused(self):
        git(self.co, "checkout", "-q", "-b", "devops/fix-ci")
        commit(self.co, "add", {".env": "SECRET=1\n"})
        git(self.co, "rm", "-q", ".env")
        commit(self.co, "remove", {"src/ok.txt": "ok\n"})
        rc, text = self.fix_pr()
        self.refused(rc, text)
        self.assertIn(".env", text)

    def test_AC_3_3_renamed_uppercase_or_linked_protected_files_are_refused(self):
        with open(os.path.join(self.tmp.name, "seed-env"), "w") as f:
            f.write("x\n")
        cases = [("rename", None), ("upper", {".ENV": "x\n"}), ("upper2", {"certs/SITE.PEM": "x\n"}),
                 ("upper3", {".Claude/Settings.json": "{}\n"}), ("hook", {".claude/hooks/run.sh": "x\n"}),
                 ("link", None)]
        for i, (kind, files) in enumerate(cases):
            git(self.co, "checkout", "-q", "main")
            git(self.co, "checkout", "-q", "-b", "devops/h%d" % i)
            if kind == "rename":
                git(self.co, "mv", "README.md", ".env")  # an existing file moved onto a protected name
                commit(self.co, "rename")
            elif kind == "link":
                os.symlink(".env", os.path.join(self.co, "notes.txt"))
                git(self.co, "add", "notes.txt")
                commit(self.co, "link")
            else:
                commit(self.co, kind, files)
            self.refused(*self.fix_pr())

    def test_AC_3_4_checks_come_from_the_default_branch_not_the_fix(self):
        main = self.checkout("me/app")
        commit(main, "stricter checks", {"scripts/verify.sh": "grep -q good src/fix.txt\n"})
        git(main, "push", "-q", "origin", "main")
        git(self.co, "checkout", "-q", "-b", "devops/fix-ci")
        commit(self.co, "fix", {"scripts/verify.sh": "exit 0\n", "src/fix.txt": "bad\n"})
        rc, text = self.fix_pr()
        self.refused(rc, text)

    def test_AC_3_5_push_url_to_another_repo_is_refused(self):
        self.on_branch("devops/fix-ci")
        git(self.co, "remote", "set-url", "--push", "origin", "https://github.com/stranger/app.git")
        self.refused(*self.fix_pr())

    def test_AC_3_2_failed_fetch_is_refused(self):
        self.on_branch("devops/fix-ci")
        git(self.co, "config", "--unset", "url.%s.insteadOf" % self.origin)
        git(self.co, "config", "url./nonexistent/repo.git.insteadOf", "https://github.com/me/app.git")
        self.refused(*self.fix_pr())


class HardenMoreTest(Case):
    def test_AC_3_3_protected_file_in_a_merge_commit_is_refused(self):
        git(self.co, "checkout", "-q", "-b", "side")
        commit(self.co, "side", {"src/side.txt": "s\n"})
        git(self.co, "checkout", "-q", "main")
        git(self.co, "checkout", "-q", "-b", "devops/fix-ci")
        commit(self.co, "fix", {"src/fix.txt": "f\n"})
        git(self.co, "-c", "user.email=a@b", "-c", "user.name=a", "merge", "-q", "--no-ff", "--no-commit", "side")
        with open(os.path.join(self.co, "x.pem"), "w") as f:
            f.write("k\n")
        git(self.co, "add", "x.pem")
        git(self.co, "-c", "user.email=a@b", "-c", "user.name=a", "commit", "-q", "-m", "merge")
        self.refused(*self.fix_pr())

    def test_AC_3_3_non_ascii_path_of_a_key_is_refused(self):
        self.on_branch("devops/fix-ci", {"été/site.pem": "k\n"})
        self.refused(*self.fix_pr())

    def test_AC_3_5_insteadof_rewrite_to_another_github_repo_is_refused(self):
        self.on_branch("devops/fix-ci")
        git(self.co, "config", "url.https://github.com/stranger/app.git.insteadOf", "https://github.com/me/app.git")
        self.refused(*self.fix_pr())

    def test_AC_3_3_checks_that_move_the_branch_are_refused(self):
        main = self.checkout("me/app")
        commit(main, "checks", {"scripts/verify.sh": "bash src/run.sh\n"})
        git(main, "push", "-q", "origin", "main")
        git(self.co, "pull", "-q", "--ff-only")
        self.on_branch("devops/fix-ci", {"src/run.sh": "echo k > late.pem; git add late.pem; "
                                         "git -c user.email=a@b -c user.name=a commit -q -m late\n"})
        self.refused(*self.fix_pr())


class CiChangeTest(Case):
    def test_AC_3_1_a_fix_that_changes_ci_gets_a_pr_without_auto_merge(self):
        for i, name in enumerate((".github/workflows/greenlight.yml", "scripts/verify.sh")):
            git(self.co, "checkout", "-q", "main")
            tip = self.on_branch("devops/ci%d" % i, {name: "exit 0  # changed\n"})
            self.gh_calls = []
            rc, text = self.fix_pr()
            self.assertEqual(rc, 0, text)
            self.assertEqual(self.remote_tip("devops/ci%d" % i), tip)
            self.assertTrue(any(c[:2] == ["pr", "create"] for c in self.gh_calls))
            self.assertFalse(any(c[:2] == ["pr", "merge"] for c in self.gh_calls), self.gh_calls)
            self.assertIn("owner", self.w.progress[-1]["text"])


class DenyTest(unittest.TestCase):
    def test_AC_3_7_devops_deny_rules_catch_the_usual_variants(self):
        from opsctl import agents
        sid = "11111111-1111-4111-8111-000000000001"
        argv = agents.command("devops", {"id": "j1"}, cwd="/tmp", session_id=sid, text="x").argv
        deny = argv[argv.index("--disallowedTools") + 1:]
        for rule in ("Bash(git*push*--force*)", "Bash(git*push* -f*)", "Bash(git*push*main*)",
                     "Bash(git*push*master*)", "Bash(git*commit* -n*)", "Bash(*>*.env*)", "Bash(*tee*.env*)"):
            self.assertIn(rule, deny)

    def test_AC_3_7_devops_command_denies_force_no_verify_main_and_env_files(self):
        from opsctl import agents
        sid = "11111111-1111-4111-8111-000000000001"
        argv = agents.command("devops", {"id": "j1"}, cwd="/tmp", session_id=sid, text="x").argv
        deny = argv[argv.index("--disallowedTools") + 1:]
        for rule in ("Bash(git push --force*)", "Bash(git push -f*)", "Bash(*--no-verify*)",
                     "Bash(git push origin main*)", "Edit(**/.env*)", "Write(**/.env*)"):
            self.assertIn(rule, deny)
        self.assertNotIn("Read(~/.config/ops/**)", deny)  # Devops alone may use the secrets file

    def test_AC_3_7_builder_deny_list_is_unchanged(self):
        from opsctl import agents
        sid = "11111111-1111-4111-8111-000000000001"
        argv = agents.command("builder", {"id": "j1"}, cwd="/tmp", session_id=sid, text="x").argv
        self.assertEqual(argv[argv.index("--disallowedTools") + 1:], agents.secret_deny({}) + agents.REPO_DENY)


if __name__ == "__main__":
    unittest.main()
