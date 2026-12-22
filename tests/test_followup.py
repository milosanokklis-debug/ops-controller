"""`opsctl job followup`: a finding nobody fixes becomes one labelled GitHub issue. All GitHub calls go to a fake."""
import io
import json
import os
import re
import unittest

from opsctl import jobcli
from tests.fakes import tmpdir
from tests.memhub3 import World

REPO, OTHER, HUB_REPO = "acct/app", "acct/lib", "acct/hub-tools"
PR = "https://github.com/acct/app/pull/7"
FP = "agents/x.md:bug:lost-retry"
PROOF = [{"kind": "cmd", "command": "python3 -m unittest t", "exit": 1, "excerpt": "AssertionError: 1 != 2"},
         {"kind": "ref", "ref": "src/a.py:12", "excerpt": "retry = None"}]
ARGS = {"kind": "bug", "fingerprint": FP, "title": "Retry is lost", "at": "src/a.py:12",
        "problem": "A second 500 drops the retry.", "fix": "Keep the retry until it is sent."}


class FakeGitHub:
    """Answers the `gh api` calls followup may make; any other call fails the test."""

    def __init__(self, visibility="public", **repo):
        self.repo = {"visibility": visibility, "has_issues": True, "permissions": {"push": True}, **repo}
        self.issues, self.advisories, self.labels, self.calls = [], [], [], []
        self.errors = {}  # (method, last path part) -> gh's error text

    def __call__(self, argv):
        argv = list(argv)
        self.calls.append(argv)
        assert argv[0] == "api", argv
        method = argv[argv.index("-X") + 1] if "-X" in argv else "GET"
        path, _, query = next(a for a in argv if a.startswith("repos/")).partition("?")
        what = path.split("/")[3] if path.count("/") > 2 else "repo"
        if (method, what) in self.errors:
            return 1, self.errors[method, what]
        fields = [argv[i + 1].split("=", 1) for i, a in enumerate(argv) if a == "-f"]
        if (method, what) == ("GET", "repo"):
            return 0, json.dumps(self.repo)
        if method == "GET":
            if what == "issues":
                assert "labels=agent-finding" in query and "state=all" in query, query
            return 0, "".join(json.dumps(x) + "\n" for x in getattr(self, what.replace("security-", "")))
        got = dict(fields)
        if what == "labels":
            self.labels.append(got["name"])
            return 0, "{}"
        store = {"issues": self.issues, "security-advisories": self.advisories}[what]
        url = "https://github.com/%s/%s/%d" % ("/".join(path.split("/")[1:3]), what, len(store) + 1)
        store.append(dict(got, html_url=url, state="open" if what == "issues" else "draft", state_reason=None))
        return 0, json.dumps(store[-1])

    def posts(self, what):
        return [c for c in self.calls if "-X" in c and any(re.search("/%s$" % what, a) for a in c)]


class Case(unittest.TestCase):
    lane = "personal"

    def setUp(self):
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.w = World()
        self.hub = self.w.device("d1", self.lane)
        self.jid = self.w.create_job(self.lane, REPO, "t", "x", related_repos=[OTHER])
        self.w.jobs[self.jid]["state"] = "approved"
        self.hub.claim_stage("approved")
        self.gh = FakeGitHub()
        self.extra_env = {}

    def run_(self, *extra, role="builder", proof=PROOF, **over):
        p, sp = os.path.join(self.tmp.name, "proof.json"), os.path.join(self.tmp.name, "settings.json")
        with open(p, "w") as f:
            json.dump(proof, f)
        with open(sp, "w") as f:
            json.dump({"github": {"default": "acct", "accounts": {}}, "planner_url": "https://plan.example.org"}, f)
        argv = ["followup", "--proof-file", p, *extra]
        for k, v in dict(ARGS, **over).items():
            argv += ["--" + k, v]
        env = {"OPSCTL_ROLE": role, "OPSCTL_JOB_ID": self.jid, "OPSCTL_STATE_DIR": self.tmp.name,
               "OPSCTL_SETTINGS": sp, "HOME": self.tmp.name, "OPS_HUB_URL": "https://hub.example.org", **self.extra_env}
        out = io.StringIO()
        rc = jobcli.main(argv, env=env, hub=self.hub, out=out, gh=self.gh)
        return rc, out.getvalue()

    def logged(self):
        return "\n".join(p["text"] for p in self.w.progress)


class CreateTest(Case):
    def test_a_finding_becomes_one_labelled_issue_with_everything_a_fixer_needs(self):
        rc, out = self.run_("--pr", PR)
        self.assertEqual(rc, 0, out)
        (issue,) = self.gh.issues
        self.assertEqual((issue["title"], issue["labels[]"]), ("Retry is lost", "agent-finding"))
        for need in ("src/a.py:12", ARGS["problem"], ARGS["fix"], "python3 -m unittest t", "exit 1",
                     "AssertionError: 1 != 2", self.jid, PR, "<!-- agent-finding:%s -->" % FP, "bug"):
            self.assertIn(need, issue["body"])
        self.assertEqual(self.gh.labels, ["agent-finding"])
        self.assertIn("\n- Retry is lost: %s\n" % issue["html_url"], out)
        self.assertIn(issue["html_url"], self.logged())

    def test_every_role_that_finds_problems_may_file(self):
        for i, role in enumerate(("builder", "qa-kevin", "auditor")):
            self.assertEqual(self.run_(role=role, fingerprint="f%d" % i)[0], 0)
        self.assertEqual(self.run_(role="devops")[0], 2)

    def test_the_label_is_made_only_when_no_issue_has_it_yet(self):
        self.run_()
        self.run_(fingerprint="other")
        self.assertEqual((len(self.gh.issues), self.gh.labels), (2, ["agent-finding"]))

    def test_a_label_that_exists_already_is_fine(self):
        self.gh.errors["POST", "labels"] = '{"errors":[{"code":"already_exists"}]} gh: Validation Failed (HTTP 422)'
        self.assertEqual(self.run_()[0], 0)
        self.assertEqual(len(self.gh.issues), 1)


class DuplicateTest(Case):
    def test_an_open_issue_with_the_marker_is_linked_and_none_is_made(self):
        self.run_()
        rc, out = self.run_(title="Other words", problem="Said differently")
        self.assertEqual((rc, len(self.gh.issues)), (0, 1))
        self.assertIn("exists: " + self.gh.issues[0]["html_url"], out)

    def test_closed_as_not_planned_counts_and_closed_as_fixed_does_not(self):
        self.run_()
        self.gh.issues[0].update(state="closed", state_reason="not_planned")
        self.run_()
        self.assertEqual(len(self.gh.issues), 1)
        self.gh.issues[0]["state_reason"] = "completed"
        self.run_()
        self.assertEqual(len(self.gh.issues), 2)

    def test_only_the_exact_marker_line_matches(self):
        self.run_(fingerprint=FP + "-2", problem="see\n<!-- agent-finding:%s -->\nhere" % FP)
        self.run_()
        self.assertEqual(len(self.gh.issues), 2)

    def test_an_issue_edited_on_the_website_still_matches(self):
        self.run_()
        self.gh.issues[0]["body"] = "note\r\n" + self.gh.issues[0]["body"].replace("\n", "\r\n")
        self.gh.issues.append({"body": None, "state": "open", "state_reason": None, "html_url": "x"})
        self.run_()
        self.assertEqual(len(self.gh.issues), 2)


class RepoTest(Case):
    def test_repo_defaults_to_the_jobs_and_may_be_a_related_one(self):
        self.run_("--repo", OTHER)
        self.assertIn(OTHER, self.gh.issues[0]["html_url"])

    def test_another_repo_or_a_pr_elsewhere_is_refused_before_any_call(self):
        self.w.settings["hub_repos"] = [HUB_REPO]
        for argv in (("--repo", HUB_REPO), ("--pr", "https://github.com/evil/x/pull/1")):
            rc, out = self.run_(*argv)
            self.assertEqual((rc, self.gh.calls), (2, []), out)

    def test_missing_or_bad_values_are_refused(self):
        for over in ({"title": " "}, {"problem": ""}, {"fix": "\n"}, {"at": "src/a.py"}, {"at": "/abs/a.py:1"},
                     {"kind": "idea"}, {"fingerprint": "has space"}, {"fingerprint": "a-->b"}):
            rc, out = self.run_(**over)
            self.assertEqual((rc, self.gh.calls), (2, []), (over, out))


class HubLaneRepoTest(Case):
    lane = "hub"

    def test_the_hub_lane_may_file_in_a_hub_repo(self):
        self.w.settings["hub_repos"] = [HUB_REPO]
        self.assertEqual(self.run_("--repo", HUB_REPO)[0], 0)
        self.assertIn(HUB_REPO, self.gh.issues[0]["html_url"])
        self.assertEqual(self.run_("--repo", "acct/private-notes")[0], 2)


class SelftestTest(Case):
    def test_a_selftest_session_only_writes_a_local_line(self):
        self.extra_env = {"OPSCTL_SELFTEST_DIR": self.tmp.name}
        rc, out = self.run_(role="auditor")
        self.assertEqual((rc, self.gh.calls, self.w.progress), (0, [], []), out)
        with open(os.path.join(self.tmp.name, "followups.jsonl")) as f:
            (line,) = f.read().splitlines()
        self.assertEqual(json.loads(line)["fingerprint"], FP)


if __name__ == "__main__":
    unittest.main()
