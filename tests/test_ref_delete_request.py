"""`opsctl job owner-action ref-delete`: a Builder or Devops asks the owner to delete one branch or deleted/ tag, with
what GitHub says about it; no command of opsctl approves one."""
import glob
import json
import os
import re

from opsctl import jobcli
from tests.test_branch_repair import BRANCH
from tests.test_owner_action import ROOT, Case

HEAD, TAG = "refs/heads/" + BRANCH, "refs/tags/deleted/ops/old/2026-12-27"


class Ask(Case):
    def setUp(self):
        super().setUp()
        self.git("tag", TAG[len("refs/tags/"):], self.three)
        self.git("push", "-q", "origin", TAG, "%s:refs/pull/7/head" % self.three, "%s:refs/pull/8/head" % self.two)

    def ask(self, ref=HEAD, commit=None, repo="me/app", reason="It holds a home address", role="builder"):
        return self.job("owner-action", "ref-delete", "--repo", repo, "--ref", ref, "--commit", commit or self.three,
                        "--reason", reason, role=role)

    def body(self):
        (jid, body), _ = self.hub.ask_branch_repair.call_args
        self.assertEqual(jid, self.jid)
        return body

    def prs(self, state):
        with open(os.path.join(self.bin, "prs.json"), "w") as f:
            json.dump([{"url": "https://github.com/me/app/pull/7", "state": state, "headRefName": BRANCH, "headRefOid": self.three,
                        "isCrossRepository": False, "mergedAt": None}], f)

    def refused(self, says, **over):
        rc, out = self.ask(**over)
        self.assertEqual(rc, 2, out)
        self.assertIn(says, out)
        self.hub.ask_branch_repair.assert_not_called()

    def test_the_ask_for_a_branch_holds_what_github_says(self):
        self.prs("OPEN")
        before = self.refs()
        for role in ("builder", "devops"):
            rc, out = self.ask(role=role)
            self.assertEqual(rc, 0, out)
            self.assertIn("end your turn", out)
            body = self.body()
            self.assertRegex(body.pop("commit_date"), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d([+-]\d\d:\d\d|Z)$")
            self.assertEqual(body, {
                "kind": "delete", "repo": "me/app", "ref": HEAD, "tip": self.three, "commit": self.three, "default_branch": "main",
                "others": ["refs/pull/7/head", TAG], "others_total": 2, "pull": "https://github.com/me/app/pull/7",
                "commit_count": 3, "why": "It holds a home address"})
        self.assertEqual(self.refs(), before)

    def test_the_ask_for_a_tag_has_no_pr_and_names_the_tags_own_object(self):
        self.prs("OPEN")
        ref = "refs/tags/deleted/ops/old/2026-12-26"
        self.git("tag", "-a", "-m", "x", ref[len("refs/tags/"):], self.three)
        self.git("push", "-q", "origin", ref)
        self.assertEqual(self.ask(ref=ref)[0], 0)
        body = self.body()
        self.assertEqual((body["ref"], body["tip"], body["commit"], body["pull"]), (ref, self.git("rev-parse", ref), self.three, None))
        self.assertEqual(sorted(body["others"]), sorted([HEAD, "refs/pull/7/head", TAG]))

    def test_a_long_list_of_other_refs_is_cut_and_counted(self):
        self.git("push", "-q", "origin", *["%s:refs/heads/x%d" % (self.three, i) for i in range(60)])
        self.assertEqual(self.ask()[0], 0)
        body = self.body()
        self.assertEqual((len(body["others"]), body["others_total"]), (50, 62))

    def test_a_merged_pr_is_not_an_open_one(self):
        self.prs("MERGED")
        self.assertEqual(self.ask()[0], 0)
        self.assertIsNone(self.body()["pull"])

    def test_a_commit_the_ref_is_not_at_is_refused(self):
        self.refused("is at " + self.three[:12], commit=self.two)
        self.refused("is at " + self.three[:12], commit="f" * 40)

    def test_a_short_or_odd_commit_is_refused(self):
        for commit in (self.three[:10], "main", "x" * 40):
            self.refused("full commit sha", commit=commit)

    def test_refs_that_are_never_deleted_and_missing_ones_are_refused(self):
        self.git("push", "-q", "origin", "%s:refs/tags/v1" % self.three)
        for ref in ("refs/heads/main", "refs/heads/master", "refs/tags/v1", "refs/pull/7/head", "refs/heads/*", BRANCH):
            self.refused("never deleted", ref=ref)
        self.refused("has no", ref="refs/heads/nope")

    def test_another_repo_and_a_reason_with_a_secret_are_refused(self):
        self.refused("not a repo of this job", repo="me/else")
        self.refused("--reason", reason=" ")
        self.refused("secret", reason="It holds ghp_" + "a1B2" * 9)


class Roles(Case):
    ask = Ask.ask

    def test_only_builder_and_devops_ask(self):
        for role in jobcli.ROLE_CMDS:
            self.assertEqual(self.ask(role=role)[0], 0 if role in ("builder", "devops") else 2, role)

    def test_no_command_approves_one(self):
        for role in jobcli.ROLE_CMDS:
            for word in ("approve", "decline"):
                self.assertEqual(self.job("owner-action", word, "--repair", "r1", role=role)[0], 2, role)
        for path in glob.glob(os.path.join(ROOT, "opsctl", "**", "*.py"), recursive=True):
            with open(path, encoding="utf-8") as f:
                self.assertIsNone(re.search(r"branch-repairs/[^\"' ]*/(approve|decline)", f.read()), path)

    def test_devops_knows_when_to_ask(self):
        with open(os.path.join(ROOT, "agents", "devops.md"), encoding="utf-8") as f:
            text = " ".join(f.read().split())
        self.assertIn("deleted/<branch>/<YYYY-MM-DD>", text)
        self.assertIn("must not stay public: no tag, `opsctl job owner-action ref-delete`", text)
