"""Step 4: each job uses the GitHub account its repo maps to; the token reaches only that job's processes."""
import json
import os
import stat
import sys
import unittest

from opsctl import run as runmod
from opsctl import state
from tests.fakes import FakeHandle, tmpdir
from tests.test_daemon import JOB, SIDS, DaemonCase

try:
    from opsctl import accounts
except ImportError:  # red: the module does not exist yet
    accounts = None

WORK_TOKEN = "gho_" + "W" * 36
HOME_TOKEN = "gho_" + "H" * 36
PR = "https://github.com/me/app/pull/3"


class FakeGh:
    def __init__(self, root, tokens):
        self.dir = os.path.join(root, "fakegh")
        os.makedirs(self.dir)
        b = os.path.join(root, "ghbin")
        os.makedirs(b)
        p = os.path.join(b, "gh")
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_gh.py")
        with open(p, "w") as f:
            f.write("#!/bin/sh\nexec %s %s \"$@\"\n" % (sys.executable, script))
        os.chmod(p, os.stat(p).st_mode | stat.S_IEXEC)
        with open(os.path.join(self.dir, "tokens.json"), "w") as f:
            json.dump(tokens, f)
        self.env = {"PATH": b + os.pathsep + os.environ.get("PATH", ""), "FAKE_GH_DIR": self.dir,
                    "HOME": root}

    def set(self, name, value):
        with open(os.path.join(self.dir, name), "w") as f:
            f.write(value)

    def calls(self):
        p = os.path.join(self.dir, "calls.jsonl")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [json.loads(l) for l in f]


GH = {"default": "me-home", "accounts": {"acme/*": "me-work", "acme/open-source": "me-home",
                                         "me/app": "me-work"}}


class LookupTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(accounts, "opsctl.accounts is missing")

    def test_AC_4_1_exact_repo_beats_owner_wildcard_beats_default(self):
        self.assertEqual(accounts.account_for(GH, "acme/open-source"), "me-home")
        self.assertEqual(accounts.account_for(GH, "acme/billing"), "me-work")
        self.assertEqual(accounts.account_for(GH, "someone/else"), "me-home")

    def test_AC_4_1_case_and_url_forms_match(self):
        self.assertEqual(accounts.account_for(GH, "ACME/Billing"), "me-work")
        self.assertEqual(accounts.account_for(GH, "https://github.com/acme/billing.git"), "me-work")

    def test_AC_4_1_no_map_gives_none(self):
        self.assertIsNone(accounts.account_for({"default": None, "accounts": {}}, "acme/billing"))
        self.assertIsNone(accounts.account_for(None, "acme/billing"))


class AccountRunCase(DaemonCase):
    def setUp(self):
        super().setUp()
        self.assertIsNotNone(accounts, "opsctl.accounts is missing")
        self.gh = FakeGh(self.tmp.name, {"me-work": WORK_TOKEN, "me-home": HOME_TOKEN})
        self.canon_env = []

    def resolver(self, gh=GH):
        return accounts.GitHub(gh, env=dict(os.environ, **self.gh.env))

    def make_run(self, job):
        def canon(repo, env=None):
            self.canon_env.append((env or {}).get("GH_TOKEN"))
            return "me/app" if repo in ("me/app", "me/app-old") else repo  # me/app-old was renamed to me/app
        r = runmod.Run(job, kit_root=self.kit, runs_dir=self.runs, launcher=self.la, hub=self.hub,
                       env=dict(self.gh.env), sh=self.sh, killpg=self.killpg, pid_alive=lambda p: p in self.alive,
                       grace=600, new_sid=lambda: next(self.sids), canon=canon)
        r.github = self.res
        return r


class EnvTest(AccountRunCase):
    def test_AC_4_2_mapped_job_gets_its_token_and_git_helper_only_in_env(self):
        self.res = self.resolver()
        self.la.add(FakeHandle("working", SIDS[0], ticks=10000))
        r = self.make_run(dict(JOB))
        r.start(0)
        self.assertIsNone(r.outcome)
        cmd, env = self.la.launched[0]
        self.assertEqual(env.get("GH_TOKEN"), WORK_TOKEN)
        keys = {env["GIT_CONFIG_KEY_%d" % i]: env["GIT_CONFIG_VALUE_%d" % i]
                for i in range(int(env["GIT_CONFIG_COUNT"]))}
        self.assertEqual(keys.get("credential.https://github.com.helper"), "!gh auth git-credential")
        self.assertNotIn(WORK_TOKEN, " ".join(cmd.argv) + cmd.stdin)
        self.assertNotIn(WORK_TOKEN, json.dumps(r.state()))
        self.assertEqual(r.state().get("github_account"), "me-work")

    def test_AC_4_2_daemon_state_file_never_holds_the_token(self):
        self.res = self.resolver()
        self.hub.jobs.append(dict(JOB))
        self.la.add(FakeHandle("working", SIDS[0], ticks=10000))
        d = self.daemon()
        self.run_for(d, 0, 5)
        with open(os.path.join(self.state_dir, state.FILE)) as f:
            self.assertNotIn(WORK_TOKEN, f.read())

    def test_AC_4_2_token_lookup_ignores_an_inherited_gh_token(self):
        self.res = accounts.GitHub(GH, env=dict(os.environ, GH_TOKEN=HOME_TOKEN, **self.gh.env))
        self.la.add(FakeHandle("working", SIDS[0], ticks=10000))
        r = self.make_run(dict(JOB))
        r.start(0)
        self.assertEqual(self.la.launched[0][1].get("GH_TOKEN"), WORK_TOKEN)

    def test_AC_4_2_no_map_leaves_env_alone(self):
        self.res = self.resolver({"default": None, "accounts": {}})
        self.la.add(FakeHandle("working", SIDS[0], ticks=10000))
        r = self.make_run(dict(JOB))
        r.start(0)
        self.assertNotIn("GH_TOKEN", self.la.launched[0][1])
        self.assertEqual([c for c in self.gh.calls() if c["argv"][:2] == ["auth", "token"]], [])


class FailClosedTest(AccountRunCase):
    def test_AC_4_3_account_not_logged_in_fails_naming_account_and_repo(self):
        self.res = self.resolver({"default": "me-home", "accounts": {"me/app": "me-gone"}})
        r = self.make_run(dict(JOB))
        r.start(0)
        self.assertIsNotNone(r.outcome)
        kind, _, note = r.outcome
        self.assertEqual(kind, "failed")
        self.assertIn("me-gone", note)
        self.assertIn("me/app", note)
        self.assertEqual(self.la.launched, [], "never falls back to another account")

    def test_AC_4_3_token_of_another_login_fails(self):
        self.res = self.resolver()
        self.gh.set("api_user", "someone-else")
        r = self.make_run(dict(JOB))
        r.start(0)
        self.assertEqual(r.outcome[0], "failed")
        self.assertIn("someone-else", r.outcome[2])
        self.assertIn("me-work", r.outcome[2])
        self.assertNotIn(WORK_TOKEN, r.outcome[2])
        self.assertEqual(self.la.launched, [])


class CanonTest(AccountRunCase):
    def test_AC_4_4_canonical_name_lookup_uses_the_mapped_token(self):
        # gh is asked only when the job's name differs from the checkout's (a rename)
        self.res = self.resolver({"default": None, "accounts": {"me/app-old": "me-work"}})
        self.la.add(FakeHandle("working", SIDS[0], ticks=10000))
        r = self.make_run(dict(JOB, repo="me/app-old"))
        r.start(0)
        self.assertIsNone(r.outcome)
        self.assertTrue(self.canon_env)
        self.assertEqual(set(self.canon_env), {WORK_TOKEN})

    def test_AC_4_4_gh_canonical_passes_env(self):
        from opsctl import kit
        env = dict(os.environ, GH_TOKEN=WORK_TOKEN, **self.gh.env)
        self.assertEqual(kit.gh_canonical("acme/private", env=env), "acme/private")
        last = self.gh.calls()[-1]
        self.assertEqual((last["argv"][:2], last["gh_token"]), (["api", "repos/acme/private"], WORK_TOKEN))


class AuthorTest(AccountRunCase):
    def test_AC_4_5_pr_from_another_account_is_named_in_the_note(self):
        self.res = self.resolver()
        self.gh.set("pr_author", "me-home")
        self.la.add(FakeHandle("OPSCTL DONE %s" % PR, SIDS[0]))
        r = self.make_run(dict(JOB))
        r.start(0)
        r.tick(1)
        kind, pr, note = r.outcome
        self.assertEqual((kind, pr), ("done", PR))
        self.assertIn("me-home", note or "")
        self.assertIn("me-work", note or "")

    def test_AC_4_5_pr_from_the_mapped_account_adds_nothing(self):
        self.res = self.resolver()
        self.gh.set("pr_author", "me-work")
        self.la.add(FakeHandle("OPSCTL DONE %s" % PR, SIDS[0]))
        r = self.make_run(dict(JOB))
        r.start(0)
        r.tick(1)
        self.assertEqual(r.outcome, ("done", PR, None))
        view = [c for c in self.gh.calls() if c["argv"][:2] == ["pr", "view"]]
        self.assertEqual(len(view), 1)
        self.assertEqual(view[0]["gh_token"], WORK_TOKEN)


if __name__ == "__main__":
    unittest.main()
