"""`opsctl job new-repo`: a private GitHub repo, only after the owner approved its exact name (job eb980679)."""
import json
import unittest

from opsctl import accounts
from opsctl.proof import Refused
from tests.fakes import tmpdir
from tests.test_accounts import FakeGh, HOME_TOKEN, WORK_TOKEN

try:
    from opsctl import newrepo
except ImportError:  # red: the module does not exist yet
    newrepo = None

JID = "eb980679-01a1-40f5-a782-f840bdb382a5"


class Case(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(newrepo, "opsctl.newrepo is missing")
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.gh = FakeGh(self.tmp.name, {"me": HOME_TOKEN, "acme-bot": WORK_TOKEN})
        self.repos()

    def repos(self, **repos):
        self.gh.set("repos.json", json.dumps({k.replace("__", "/"): v for k, v in repos.items()}))

    def argvs(self):
        return [c["argv"] for c in self.gh.calls()]

    def posts(self):
        return [a for a in self.argvs() if "POST" in a]

    def only_allowed_writes(self):
        for a in self.argvs():
            self.assertNotIn("DELETE", a)
            self.assertNotIn("PATCH", a)
            self.assertNotIn("transfer", " ".join(a))
        for a in self.posts():
            self.assertTrue(a[3] == "user/repos" or a[3].endswith("/rename"), a)


class CreateTest(Case):
    def create(self, raw="launcher", github=None):
        gh = accounts.GitHub({"default": "me", "accounts": {}} if github is None else github, self.gh.env)
        return newrepo.create(gh, newrepo.full_name(raw, gh.default_login), JID)

    def refused(self, raw="launcher", github=None):
        with self.assertRaises(Refused) as c:
            self.create(raw, github)
        self.assertEqual(self.posts(), [], raw)
        return str(c.exception)

    def test_a_free_name_becomes_a_private_repo_with_a_commit_on_main(self):
        self.assertEqual(self.create(), {"full": "me/launcher", "url": "https://github.com/me/launcher", "sha": "a" * 40})
        self.assertEqual(self.posts(), [["api", "-X", "POST", "user/repos", "-f", "name=launcher", "-F", "private=true",
                                         "-F", "auto_init=true", "-f",
                                         "description=Created by opsctl job " + JID]])
        self.assertLess(len(self.argvs()), 10)
        for c in self.gh.calls():
            self.assertNotIn(HOME_TOKEN, " ".join(c["argv"]))
        self.assertEqual(self.gh.calls()[-1]["gh_token"], HOME_TOKEN)
        self.only_allowed_writes()

    def test_only_the_new_repos_own_default_branch_is_renamed_to_main(self):
        self.repos(POST={"default_branch": "master"})
        self.assertEqual(self.create("me/launcher")["sha"], "a" * 40)
        self.assertEqual(self.posts()[1:], [["api", "-X", "POST", "repos/me/launcher/branches/master/rename", "-f",
                                             "new_name=main"]])
        self.only_allowed_writes()

    def test_an_existing_name_is_refused(self):
        self.repos(me__launcher={"full_name": "me/launcher", "private": True, "description": None,
                                 "default_branch": "main", "sha": "b" * 40})
        self.assertIn("me/launcher already exists", self.refused())
        self.assertIn("already exists", self.refused("me/Launcher"))

    def test_another_owner_a_bad_name_or_no_default_account_is_refused(self):
        self.assertIn("acme", self.refused("acme/launcher"))
        for raw in ("", ".", "..", "a..b", "x.git", "x.GIT", "a b", "a/b/c", "me/", "x" * 101, "https://github.com/me/x",
                    "-x", ".x", "x\n"):
            self.refused(raw)
        self.assertIn("github.default", self.refused(github={"default": None, "accounts": {}}))
        self.assertEqual(self.argvs(), [])

    def test_a_name_mapped_to_another_account_is_refused(self):
        self.assertIn("acme-bot", self.refused(github={"default": "me", "accounts": {"me/launcher": "acme-bot"}}))

    def test_a_failed_check_is_not_a_free_name(self):
        self.repos(me__launcher={"error": "gh: Server Error (HTTP 500)"})
        self.assertIn("500", self.refused())

    def test_a_public_or_differently_named_result_is_an_error_and_changes_nothing(self):
        for over in ({"private": False, "default_branch": "master"}, {"full_name": "me/other", "default_branch": "master"}):
            self.repos(POST=over)
            n = len(self.posts())
            with self.assertRaises(accounts.AccountError):
                self.create()
            self.assertEqual(len(self.posts()), n + 1, over)
        self.only_allowed_writes()

    def test_githubs_error_is_shown_without_the_token(self):
        self.repos(POST={"error": "gh: Resource not accessible (HTTP 403) " + HOME_TOKEN})
        with self.assertRaises(accounts.AccountError) as c:
            self.create()
        self.assertIn("HTTP 403", str(c.exception))
        self.assertNotIn(HOME_TOKEN, str(c.exception))
        self.assertEqual(len(self.posts()), 1)


if __name__ == "__main__":
    unittest.main()
