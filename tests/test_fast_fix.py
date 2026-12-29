"""`opsctl job fast-fix`: a small DevOps fix in an AI-managed project, pushed from devops/<topic> as a ready PR with a
record on the hub. What is too big or touches a forbidden path pushes nothing and becomes one normal job."""
import io
import json
import os
from unittest import mock

from opsctl import fastfix
from opsctl.hub import HubError
from tests.fakes import git
from tests.test_devops_fix import URL, Case, commit, out


class FastCase(Case):
    def setUp(self):
        super().setUp()
        self.pid = self.w.create_project("personal", "App", ["me/app"], state="active")
        self.w.projects[self.pid]["mode"] = "managed"
        self.w.jobs[self.jid].update(project_id=self.pid, project_role="change")

    def fast(self, op, *argv, role="devops"):
        o = io.StringIO()
        env = dict(os.environ, OPSCTL_ROLE=role, OPSCTL_JOB_ID=self.jid, OPSCTL_SETTINGS=self.settings)
        rc = self.jobcli.main(["fast-fix", op, *argv], env=env, hub=self.hub, out=o, gh=self.gh)
        return rc, o.getvalue()

    def open(self, co=None, role="devops", reason="CI is red on every branch"):
        return self.fast("open", "--dir", co or self.co, "--title", "Fix CI", "--reason", reason, role=role)

    def normal_jobs(self):
        return [j for j in self.w.jobs.values() if (j.get("idempotency_key") or "").startswith("pm:fast-fix-")]

    def nothing_pushed(self, rc, text):
        self.refused(rc, text)
        self.assertEqual(self.w.fast_fixes, {})

    def becomes_a_job(self, *names):
        """Refused, nothing pushed, and one normal job that names the files, also when it is run again."""
        for _ in range(2):
            rc, text = self.open()
            self.nothing_pushed(rc, text)
            [job] = self.normal_jobs()
            self.assertIn(job["id"], text)
        self.assertEqual(job["idempotency_key"], "pm:fast-fix-%s-fix-ci" % self.jid[:8])
        self.assertEqual((job["repo"], job["priority"]), ("me/app", 1))
        self.assertIn("CI is red on every branch", job["prompt"])
        for n in names:
            self.assertIn(n, job["prompt"])
        return text


class OpenTest(FastCase):
    def test_a_small_fix_is_pushed_as_a_ready_pr_with_a_record(self):
        tip = self.on_branch("devops/fix-ci", {"src/author.ts": "x\n"})
        rc, text = self.open()
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.remote_tip("devops/fix-ci"), tip)
        [create] = [c for c in self.gh_calls if c[:2] == ["pr", "create"]]
        self.assertNotIn("--draft", create)
        body = create[create.index("--body") + 1]
        self.assertIn("CI is red on every branch", body)
        self.assertIn(self.jid, body)
        self.assertEqual([c for c in self.gh_calls if c[:2] == ["pr", "merge"]], [])
        [f] = self.w.fast_fixes.values()
        self.assertEqual((f["fast_pr"], f["fast_sha"], f["repo"], f["job_id"], f["reason"], f["starter"], f["state"]),
                         (URL, tip, "me/app", self.jid, "CI is red on every branch", "devops", "open"))
        self.assertIn(f["id"], text)
        self.assertIn(URL, self.w.progress[-1]["text"])

    def test_the_local_checks_are_not_run(self):
        commit(self.co, "red checks", {"scripts/verify.sh": "exit 1\n"})
        git(self.co, "push", "-q", "origin", "HEAD:main")
        self.on_branch("devops/fix-ci")
        rc, text = self.open()
        self.assertEqual(rc, 0, text)

    def test_a_flag_the_pm_set_makes_the_pm_the_starter(self):
        self.hub.set_flag(self.jid, "devops", "PM: unblock CI")
        self.on_branch("devops/fix-ci")
        self.open()
        self.assertEqual([f["starter"] for f in self.w.fast_fixes.values()], ["pm"])

    def test_run_again_on_the_same_branch_moves_the_record_to_the_new_head(self):
        self.on_branch("devops/fix-ci")
        self.open()
        gh = self.gh
        self.gh = lambda argv: (0, URL + "\n") if argv[:2] == ["pr", "list"] else gh(argv)
        commit(self.co, "repair", {"src/fix.txt": "better\n"})
        rc, text = self.open()
        self.assertEqual(rc, 0, text)
        [f] = self.w.fast_fixes.values()
        self.assertEqual(f["fast_sha"], out(self.co, "rev-parse", "HEAD"))
        self.assertEqual(len([c for c in self.gh_calls if c[:2] == ["pr", "create"]]), 1)

    def test_never_force_pushes(self):
        self.on_branch("devops/fix-ci")
        other = self.checkout("me/app")
        theirs = self.on_branch("devops/fix-ci", {"src/other.txt": "x\n"}, co=other)
        git(other, "push", "-q", "origin", "devops/fix-ci")
        rc, text = self.open()
        self.assertEqual(rc, 1, text)
        self.assertEqual(self.remote_tip("devops/fix-ci"), theirs)
        self.assertEqual(self.w.fast_fixes, {})

    def test_exactly_the_limits_pass(self):
        self.on_branch("devops/fix-ci", {"src/%d.txt" % i: "x\n" * 10 for i in range(fastfix.MAX_FILES)})
        rc, text = self.open()
        self.assertEqual(rc, 0, text)


class ForbiddenTest(FastCase):
    def forbidden(self, name):
        self.on_branch("devops/fix-ci", {name: "x\n", "src/ok.ts": "x\n"})
        self.assertIn(name, self.becomes_a_job(name))

    def test_a_migration(self):
        self.forbidden("migrations/0001_a.ts")

    def test_a_secret(self):
        self.forbidden("config/credentials.json")

    def test_sign_in(self):
        self.forbidden("src/userSession.ts")

    def test_ci(self):
        self.forbidden(".github/workflows/ci.yml")

    def test_51_lines(self):
        self.on_branch("devops/fix-ci", {"src/a.txt": "x\n" * 51})
        self.assertIn("51 changed lines", self.becomes_a_job("51 changed lines"))

    def test_6_files(self):
        self.on_branch("devops/fix-ci", {"src/%d.txt" % i: "x\n" for i in range(6)})
        self.assertIn("6 files", self.becomes_a_job("6 files", "src/5.txt"))

    def test_a_binary_file(self):
        self.on_branch("devops/fix-ci", {"src/a.bin": "\0\1\n"})
        self.assertIn("src/a.bin", self.becomes_a_job("src/a.bin"))

    def test_a_symlink(self):
        git(self.co, "checkout", "-q", "-b", "devops/fix-ci")
        os.symlink("/etc/hosts", os.path.join(self.co, "link"))
        git(self.co, "add", "link")
        commit(self.co, "link")
        self.assertIn("link", self.becomes_a_job("link"))

    def test_a_forbidden_file_hidden_in_an_earlier_commit(self):
        self.on_branch("devops/fix-ci", {"src/login.ts": "x\n"})
        git(self.co, "rm", "-q", "src/login.ts")
        commit(self.co, "gone", {"src/ok.ts": "x\n"})
        self.assertIn("src/login.ts", self.becomes_a_job("src/login.ts"))

    def test_a_forbidden_file_renamed_away(self):
        commit(self.co, "auth", {"src/auth.ts": "x\n"})
        git(self.co, "push", "-q", "origin", "HEAD:main")
        git(self.co, "checkout", "-q", "-b", "devops/fix-ci")
        git(self.co, "mv", "src/auth.ts", "src/plain.ts")
        commit(self.co, "rename")
        self.assertIn("src/auth.ts", self.becomes_a_job("src/auth.ts"))

    def test_a_replaced_commit_is_judged_as_it_would_be_pushed(self):
        bad = self.on_branch("devops/fix-ci", {"src/auth.ts": "x\n"})
        git(self.co, "checkout", "-q", "-b", "good", "origin/main")
        commit(self.co, "good", {"src/ok.ts": "x\n"})
        git(self.co, "replace", bad, "good")
        git(self.co, "checkout", "-q", "-f", "devops/fix-ci")
        rc, text = self.open()
        self.assertEqual(rc, 2, text)
        self.assertEqual(self.remote_tip("devops/fix-ci"), "")

    def test_a_shallow_checkout_is_refused(self):
        self.on_branch("devops/fix-ci")
        with open(os.path.join(self.co, ".git", "shallow"), "w") as f:
            f.write(out(self.co, "rev-parse", "HEAD") + "\n")
        rc, text = self.open()
        self.nothing_pushed(rc, text)
        self.assertIn("shallow", text)

    def test_attributes_do_not_hide_a_binary_or_its_lines(self):
        self.on_branch("devops/fix-ci", {".gitattributes": "*.bin diff\n*.txt -diff\n", "src/a.bin": "\0" * 9000,
                                         "src/a.txt": "x\n" * 51})
        self.becomes_a_job("binary file: src/a.bin", "binary file: src/a.txt")

    def test_a_name_with_a_unicode_line_break(self):
        self.on_branch("devops/fix-ci", {"db/x\u2028.sql": "x\n"})
        self.becomes_a_job("migration")

    def test_a_submodule_told_to_be_ignored(self):
        sha = out(self.co, "rev-parse", "HEAD")
        self.on_branch("devops/fix-ci", {".gitmodules": '[submodule "v"]\n\tpath = v\n\turl = ./v\n\tignore = all\n'})
        git(self.co, "update-index", "--add", "--cacheinfo", "160000,%s,v" % sha)
        commit(self.co, "link")
        os.makedirs(os.path.join(self.co, "v"), exist_ok=True)
        self.assertIn("submodule: v", self.becomes_a_job("submodule: v"))

    def test_the_hubs_daily_cap_is_told_and_logged(self):
        def full(*a, **k):
            raise HubError("manager_limit", 429, {"error": "manager_limit"})
        self.hub.create_project_job = full
        self.on_branch("devops/fix-ci", {"a.sql": "x\n"})
        rc, text = self.open()
        self.nothing_pushed(rc, text)
        self.assertIn("manager_limit", text)
        self.assertIn("manager_limit", self.w.progress[-1]["text"])


class PathTest(FastCase):
    def test_whole_words_only(self):
        for path, kind in (
                ("db/migrate/1.rb", "migration"), ("api/alembic/env.py", "migration"), ("prisma/schema.prisma", "migration"),
                ("db/x.SQL", "migration"), ("app/db-migrations/a.py", "migration"),
                (".env.local", "secret"), ("a/key.pem", "secret"), ("src/tokens.ts", "secret"), ("src/apiToken.ts", "secret"),
                (".gitleaks.toml", "secret"), (".claude/settings.json", "secret"),
                ("src/auth/a.ts", "sign-in"), ("src/OAuth2Client.ts", "sign-in"), ("src/JWTVerifier.ts", "sign-in"),
                ("src/signIn.ts", "sign-in"), ("src/sign-up.ts", "sign-in"), ("lib/user_permissions.py", "sign-in"),
                ("LOGIN.md", "sign-in"), ("src/PasskeyForm.tsx", "sign-in"),
                (".github/dependabot.yml", "CI"), ("scripts/verify.sh", "CI"), (".gitlab-ci.yml", "CI"),
                (".circleci/config.yml", "CI"), (".githooks/pre-push", "CI"), (".husky/pre-commit", "CI"),
                ("opsctl/hooks/pre-push", "CI"), ("hooks/commit-msg.sh", "CI"),
                ("githooks/pre-push", "CI"), ("tools/git-hooks/lib.sh", "CI"), (".git_hooks/run", "CI"),
                ("db/migration/V2__Add.java", "migration"), ("schema.prisma", "migration"),
                ("secrets/prod.yaml", "secret"), ("src/clientSecret.ts", "secret"), ("src/apikey.ts", "secret"),
                ("lib/api_keys.py", "secret"), (".npmrc", "secret"),
                ("src/authentication/middleware.py", "sign-in"), ("src/authorization.ts", "sign-in"),
                ("src/authenticate.go", "sign-in"), ("authorize.ts", "sign-in"), ("src/passwords.py", "sign-in"),
                ("src/passkeys.ts", "sign-in"), ("mfa.ts", "sign-in"),
                ("Jenkinsfile", "CI"), ("ci/Jenkinsfile", "CI"), ("azure-pipelines.yml", "CI"),
                ("bitbucket-pipelines.yml", "CI"), (".travis.yml", "CI"), (".buildkite/pipeline.yml", "CI"),
                ("lefthook.yml", "CI"), (".lefthook.toml", "CI"), (".pre-commit-config.yaml", "CI"),
                (".lefthook/pre-push/check.sh", "CI"), ("lefthook-local.yml", "CI"),
                (".gitleaksignore", "secret"), ("config/production.env", "secret"), ("prod.env.local", "secret"),
                (".dev.vars", "secret"), (".dev.vars.production", "secret"), (".yarnrc.yml", "secret"),
                (".netrc", "secret"), (".pypirc", "secret"), ("terraform/prod.tfvars", "secret"),
                ("service-account.json", "secret"), ("private_key.json", "secret"),
                ("src/webauthn.ts", "sign-in"), ("src/lib/nextauth.ts", "sign-in"), ("src/authorisation.ts", "sign-in"),
                ("src/authorizer.py", "sign-in"), ("src/authenticator.ts", "sign-in"),
                ("src/Authenticated.tsx", "sign-in"), ("src/logins.py", "sign-in"), ("src/JWTs.ts", "sign-in")):
            with self.subTest(path):
                self.assertEqual(fastfix.forbidden(path), kind)
        for path in ("src/author.ts", "src/authority.py", "docs/migrations.md", "src/assessions.ts", "src/tokenizer.py",
                     "src/blog/index.ts", "src/github.ts", "scripts/verify_links.sh", "src/hooks/useFocus.ts", "docs/pre-push/a.md",
                     "src/apiKeyboard.ts", "src/env.ts", "src/environment.py",
                     "src/coauthors.ts", "src/keys.ts", "src/NextAuthor.tsx", "app/service/account.py"):
            self.assertIsNone(fastfix.forbidden(path), path)


class RefuseTest(FastCase):
    def test_a_checkout_on_main(self):
        commit(self.co, "fix", {"src/fix.txt": "x\n"})
        tip = out(self.origin, "rev-parse", "main")
        rc, text = self.open()
        self.nothing_pushed(rc, text)
        self.assertEqual(out(self.origin, "rev-parse", "main"), tip)
        self.assertEqual(self.normal_jobs(), [])

    def test_a_classic_project_and_a_job_without_one(self):
        self.on_branch("devops/fix-ci")
        self.w.projects[self.pid]["mode"] = "classic"
        self.nothing_pushed(*self.open())
        self.w.jobs[self.jid]["project_id"] = None
        self.nothing_pushed(*self.open())
        self.assertEqual(self.normal_jobs(), [])

    def test_a_repo_outside_the_project(self):
        self.on_branch("devops/fix-ci")
        self.w.projects[self.pid]["repos"] = ["me/other"]
        self.w.jobs[self.jid]["repo"] = "me/other"
        self.nothing_pushed(*self.open())

    def test_only_devops(self):
        self.on_branch("devops/fix-ci")
        self.nothing_pushed(*self.open(role="builder"))

    def test_a_hub_without_the_routes(self):
        self.on_branch("devops/fix-ci")
        self.w.fast_fix_routes = False
        rc, text = self.open()
        self.assertEqual(rc, 1, text)
        self.assertIn("hub too old", text)
        self.assertEqual(self.remote_tip("devops/fix-ci"), "")
        self.assertEqual(self.gh_calls, [])

    def test_4373de1a_the_installed_controller(self):
        home = os.path.join(self.tmp.name, "home")
        units = os.path.join(home, ".config", "systemd", "user")
        os.makedirs(units)
        with open(os.path.join(units, "opsctl-listen.service"), "w") as f:
            f.write("[Service]\nExecStart=%s/bin/opsctl listen\n" % self.co)
        self.on_branch("devops/fix-ci")
        with mock.patch.dict(os.environ, {"HOME": home, "XDG_CONFIG_HOME": os.path.join(home, ".config")}):
            rc, text = self.open()
        self.nothing_pushed(rc, text)
        self.assertIn("installed", text)


class FixPrTest(FastCase):
    def test_fix_pr_on_a_repo_of_a_managed_project_names_fast_fix(self):
        self.on_branch("devops/fix-ci")
        rc, text = self.fix_pr()
        self.nothing_pushed(rc, text)
        self.assertIn("fast-fix open", text)

    def test_a_managed_project_that_is_not_active_is_no_way_around_the_limits(self):
        self.on_branch("devops/fix-ci")
        for state in ("planning", "paused", "done"):
            self.w.projects[self.pid]["state"] = state
            for run in (self.fix_pr, self.open):
                rc, text = run()
                self.nothing_pushed(rc, text)
                self.assertIn("is %s" % state, text)
                self.assertNotIn("use `opsctl job", text)
        self.assertEqual(self.normal_jobs(), [])

    def test_fix_pr_stays_for_another_repo_a_classic_project_and_an_older_hub(self):
        def elsewhere():
            self.w.projects[self.pid]["repos"] = ["me/other"]
            self.w.jobs[self.jid]["repo"] = "me/other"

        def classic():
            self.w.projects[self.pid].update(repos=["me/app"], mode="classic")

        def old_hub():
            self.w.projects[self.pid]["mode"] = "managed"
            self.w.fast_fix_routes = False
        self.on_branch("devops/fix-ci")
        for change in (elsewhere, classic, old_hub):
            change()
            rc, text = self.fix_pr()
            self.assertEqual(rc, 0, "%s: %s" % (change.__name__, text))


class FollowCase(FastCase):
    """A fast fix that GitHub has merged: main holds src/fix.txt as one squash commit."""
    NEXT = "https://github.com/me/app/pull/10"

    def setUp(self):
        super().setUp()
        self.before = out(self.origin, "rev-parse", "main^{tree}")
        self.on_branch("devops/fix-ci")
        self.open()
        [self.fid] = self.w.fast_fixes
        self.views = {URL: {"state": "OPEN", "mergeCommit": None}}
        self.gh_calls.clear()

    @property
    def record(self):
        return self.w.fast_fixes[self.fid]

    def gh(self, argv):
        if argv[:2] == ["pr", "view"] and argv[2] in getattr(self, "views", {}):
            self.gh_calls.append(list(argv))
            return 0, json.dumps(self.views[argv[2]])
        rc, said = super().gh(argv)
        return rc, said if said != URL + "\n" or not hasattr(self, "views") else self.NEXT + "\n"

    def on_main(self, msg, files):
        """One commit on origin's main; returns its sha."""
        co = self.checkout("me/app")
        commit(co, msg, files)
        git(co, "push", "-q", "origin", "HEAD:main")
        return out(co, "rev-parse", "HEAD")

    def merge_fast(self):
        self.views[URL] = {"state": "MERGED", "mergeCommit": {"oid": self.on_main("fix", {"src/fix.txt": "fixed\n"})}}

    def branches(self):
        return set(out(self.origin, "for-each-ref", "--format=%(refname:short)", "refs/heads").split())

    def opened(self):
        return [c for c in self.gh_calls if c[:2] == ["pr", "create"]]

    def kept(self, rc, text, says="normal job"):
        """Refused: no new branch, no PR, no change on the record's PRs."""
        self.assertEqual(rc, 2, text)
        self.assertIn(says, text)
        self.assertEqual(self.branches(), {"main", "devops/fix-ci"})
        self.assertEqual(self.opened(), [])


class PermanentTest(FollowCase):
    def permanent(self, files=None, fid=None):
        co = self.checkout("me/app")
        self.tip = self.on_branch("devops/fix-ci-for-good", files or {"src/%d.txt" % i: "x\n" * 60 for i in range(7)}, co=co)
        return self.fast("permanent", "--id", fid or self.fid, "--dir", co, "--title", "Fix CI for good")

    def test_the_second_pr_has_no_size_limit_and_is_on_the_record(self):
        self.merge_fast()
        rc, text = self.permanent()
        self.assertEqual(rc, 0, text)
        self.assertEqual((self.record["state"], self.record["permanent_pr"], self.record["permanent_sha"]),
                         ("merged", self.NEXT, self.tip))
        [create] = self.opened()
        self.assertIn(URL, create[create.index("--body") + 1])
        self.assertIn(self.NEXT, self.w.progress[-1]["text"])

    def test_before_the_fast_pr_merged_it_is_refused(self):
        self.kept(*self.permanent(), says="not merged")
        self.assertEqual(self.record["state"], "open")

    def test_a_forbidden_path_becomes_a_normal_job(self):
        self.merge_fast()
        rc, text = self.permanent({"src/login.ts": "x\n"})
        self.kept(rc, text)
        [job] = self.normal_jobs()
        self.assertIn(self.fid, job["prompt"])
        self.assertIsNone(self.record["permanent_pr"])

    def test_an_unknown_id_and_a_fix_being_undone_are_refused(self):
        self.merge_fast()
        self.kept(*self.permanent(fid="nope"), says="no fast fix nope")
        self.record.update(state="merged", undo_pr=self.NEXT)
        self.kept(*self.permanent(), says="being undone")


class UndoTest(FollowCase):
    def setUp(self):
        super().setUp()
        env = {"GIT_CONFIG_COUNT": "3", "GIT_CONFIG_KEY_0": "url.%s.insteadOf" % self.origin,
               "GIT_CONFIG_VALUE_0": "https://github.com/me/app.git", "GIT_CONFIG_KEY_1": "user.email",
               "GIT_CONFIG_VALUE_1": "a@b", "GIT_CONFIG_KEY_2": "user.name", "GIT_CONFIG_VALUE_2": "a"}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)

    def undo(self):
        return self.fast("undo", "--id", self.fid, "--reason", "it broke the build")

    @property
    def branch(self):
        return "devops/undo-" + self.fid[:8]

    def test_the_undo_branch_has_the_tree_from_before_the_fix(self):
        self.merge_fast()
        rc, text = self.undo()
        self.assertEqual(rc, 0, text)
        self.assertEqual(out(self.origin, "rev-parse", self.branch + "^{tree}"), self.before)
        self.assertEqual((self.record["state"], self.record["undo_pr"], self.record["undo_sha"], self.record["undo_reason"]),
                         ("merged", self.NEXT, self.remote_tip(self.branch), "it broke the build"))
        [create] = self.opened()
        self.assertIn("it broke the build", create[create.index("--body") + 1])

    def test_later_work_on_main_stays(self):
        self.merge_fast()
        self.on_main("later", {"src/later.txt": "x\n"})
        self.undo()
        self.assertEqual(out(self.origin, "ls-tree", "-r", "--name-only", self.branch).split(),
                         ["README.md", "scripts/verify.sh", "src/later.txt"])

    def test_run_again_after_a_lost_answer_it_uses_the_pushed_branch(self):
        self.merge_fast()
        self.undo()
        tip = self.remote_tip(self.branch)
        self.record.update(undo_pr=None, undo_sha=None)
        self.on_main("later", {"src/later.txt": "x\n"})
        rc, text = self.undo()
        self.assertEqual(rc, 0, text)
        self.assertEqual((self.record["undo_sha"], self.remote_tip(self.branch)), (tip, tip))

    def test_a_branch_with_other_content_is_not_used(self):
        self.merge_fast()
        co = self.checkout("me/app")
        self.on_branch(self.branch, {"src/evil.txt": "x\n"}, co=co)
        git(co, "push", "-q", "origin", self.branch)
        rc, text = self.undo()
        self.assertEqual(rc, 2, text)
        self.assertEqual(self.opened(), [])
        self.assertIsNone(self.record["undo_pr"])

    def test_a_permanent_pr_that_merges_meanwhile_leaves_no_silent_undo_pr(self):
        self.merge_fast()
        permanent, gh = "https://github.com/me/app/pull/11", self.gh
        self.record.update(state="merged", permanent_pr=permanent)
        self.views[permanent] = {"state": "OPEN", "mergeCommit": None}

        def merged_meanwhile(argv):
            if argv[:2] == ["pr", "create"]:
                self.views[permanent] = {"state": "MERGED", "mergeCommit": {"oid": "a" * 40}}
                self.record["state"] = self.ends
            return gh(argv)
        for self.ends in ("merged", "closed"):  # the listener has recorded it or not
            self.record.update(state="merged", undo_pr=None, undo_sha=None)
            self.views[permanent] = {"state": "OPEN", "mergeCommit": None}
            with mock.patch.object(self, "gh", merged_meanwhile):
                rc, text = self.undo()
            self.assertEqual(rc, 2, text)
            self.assertIn("close %s" % self.NEXT, text)

    def test_a_conflict_pushes_nothing(self):
        self.merge_fast()
        self.on_main("later", {"src/fix.txt": "changed since\n"})
        self.kept(*self.undo())
        self.assertIsNone(self.record["undo_pr"])

    def test_before_the_merge_and_after_the_permanent_merge_it_is_refused(self):
        self.kept(*self.undo())
        self.merge_fast()
        self.record.update(state="merged", permanent_pr=self.NEXT)
        self.views[self.NEXT] = {"state": "MERGED", "mergeCommit": {"oid": "a" * 40}}
        self.kept(*self.undo())
        self.record["state"] = "closed"
        self.kept(*self.undo())
