"""`opsctl job new-repo`: a private GitHub repo, only after the owner approved its exact name (job eb980679)."""
import io
import json
import os
import subprocess
import sys
import unittest

from opsctl import accounts, agents, jobcli, projectcli
from opsctl.hub import HubError
from opsctl.proof import Refused
from tests import test_listener
from tests.agentsim import ScriptLauncher
from tests.fakes import tmpdir
from tests.memhub3 import World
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
        self.repos(me__launcher={"error": "gh: Server Error (HTTP 500) " + HOME_TOKEN})
        why = self.refused()
        self.assertIn("500", why)
        self.assertNotIn(HOME_TOKEN, why)

    def test_a_token_at_the_cut_of_a_long_error_does_not_leak_in_part(self):
        self.repos(me__launcher={"error": "x" * 190 + HOME_TOKEN})
        self.assertNotIn(HOME_TOKEN[:8], self.refused())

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


class CommandCase(Case):
    """`opsctl job new-repo ask|create`: the approval is read from the hub's questions."""
    PREFIX = "NEW REPO: create the private GitHub repo me/launcher? "

    def setUp(self):
        super().setUp()
        self.w = World()
        self.start("personal")

    def start(self, lane, settings_lane=None, github=None):
        self.hub = self.w.device("d-" + lane, lane)
        self.jid = self.w.create_job(lane, "", "Launcher", "Build a launcher")
        self.w.submit(self.jid)
        self.hub.claim_stage("qualifying")
        self.gh.set("settings.json", json.dumps({"lane": settings_lane or lane,
                                                 "github": {"default": "me"} if github is None else github}))

    def job(self, *argv, role="qualifier"):
        env = dict(self.gh.env, OPSCTL_ROLE=role, OPSCTL_JOB_ID=self.jid, OPSCTL_STATE_DIR=self.tmp.name,
                   OPSCTL_SETTINGS=self.gh.dir + "/settings.json")
        out = io.StringIO()
        return jobcli.main(list(argv), env=env, hub=self.hub, out=out), out.getvalue()

    def ask(self, name="launcher", **kw):
        return self.job("new-repo", "ask", "--name", name, "--why", "the app's\ncode", **kw)

    def create(self, name="launcher", **kw):
        return self.job("new-repo", "create", "--name", name, **kw)

    def answered(self, text, by="person:owner", name="launcher"):
        self.assertEqual(self.ask(name)[0], 0)
        self.w._answer(self.w.questions[-1]["id"], text, by)
        self.hub.claim_stage("qualifying")

    def entries(self):
        return [p["text"] for p in self.w.progress if p["job_id"] == self.jid]

    def refused(self, rc_out, why=""):
        self.assertEqual(rc_out[0], 2, rc_out)
        self.assertIn(why, rc_out[1])
        self.assertEqual(self.posts(), [])
        self.assertEqual(self.entries(), [])


class CommandTest(CommandCase):
    def test_ask_posts_one_owner_question_with_the_exact_text(self):
        rc, out = self.ask()
        self.assertEqual(rc, 0, out)
        self.assertIn("end your turn", out)
        q, = self.w.questions
        self.assertEqual(q["audience"], "owner")
        self.assertEqual(q["text"], self.PREFIX + "the app's code Answer \"yes\" to approve this exact name, or give "
                         "another name.")
        rc, out = self.ask()
        self.assertEqual(rc, 0, out)
        self.assertIn("already", out)
        self.assertEqual(len(self.w.questions), 1)

    def test_the_owners_yes_creates_the_repo_with_an_entry_before_and_after(self):
        self.answered("Yes.")
        at_post, real = [], self.hub.progress
        self.hub.progress = lambda *a, **kw: (at_post.append(len(self.posts())), real(*a, **kw))[1]
        rc, out = self.create()
        self.assertEqual(rc, 0, out)
        self.assertEqual(at_post, [0, 1])
        before, after = self.entries()
        for want in ("me/launcher", self.w.questions[0]["id"], "person:owner"):
            self.assertIn(want, before)
        for want in ("https://github.com/me/launcher", "a" * 40):
            self.assertIn(want, after)
        self.assertIn("--repo me/launcher", out)
        self.assertNotIn(HOME_TOKEN, out + before + after)
        self.only_allowed_writes()

    def test_these_answers_approve(self):
        site = "service:" + agents.OWNER_SITE_CLIENTS[0]
        for text, by in (("approve", "mcp:claude"), ("GO AHEAD!", site), ("ok me/launcher", "person:o"),
                         ("approved, launcher.", "person:o"), ('yes: "sure, make it"', "console:personal")):
            self.repos()
            self.start("personal")
            self.answered(text, by)
            rc, out = self.create()
            self.assertEqual(rc, 0, (text, by, out))

    def test_these_answers_do_not_approve(self):
        for text, by in (("no", "person:o"), ("yes but call it foo", "person:o"), ("yes me/other", "person:o"),
                         ("yes?", "person:o"), ("", "person:o"), ("yes", "device:d1"), ("yes", "service:hub"),
                         ("yes", "github"), ("yes", None), ("yes", "console:personal"), ('yes: ""', "console:personal"),
                         ('yes: "sure"', "console:work"), ('yes: "sure"', "device:d1"), ('no: "never"', "console:personal"),
                         ("(closed: the owner approved the handoff)", "person:o")):
            self.start("personal")
            self.answered(text, by)
            self.refused(self.create(), "has not approved")

    def test_no_question_an_open_one_or_another_names_approval_is_no_approval(self):
        self.refused(self.create(), "has not approved")
        self.ask()
        self.refused(self.create())
        self.w.jobs[self.jid]["state"] = "qualifying"
        self.refused(self.create(), "has not approved")
        self.w.jobs[self.jid]["state"] = "needs_answers"
        self.start("personal")
        self.answered("yes", name="launcher2")
        self.refused(self.create(), "has not approved")

    def test_a_question_of_another_audience_or_text_is_no_approval(self):
        self.answered("yes")
        q = self.w.questions[-1]
        q["audience"] = "steven"
        self.refused(self.create(), "has not approved")
        q.update(audience="owner", text="Is this fine? " + q["text"])
        self.refused(self.create(), "has not approved")

    def test_the_newest_answer_decides(self):
        self.answered("yes")
        self.w.now += 60
        self.answered("no")
        self.refused(self.create(), "has not approved")
        self.w.now += 60
        self.answered("yes")
        self.w.questions.reverse()
        self.assertEqual(self.create()[0], 0)

    def test_nothing_is_created_when_the_first_entry_fails(self):
        self.answered("yes")

        def down(*a, **kw):
            raise HubError("internal", 500, {})
        self.hub.progress = down
        self.assertEqual(self.create()[0], 1)
        self.assertEqual(self.posts(), [])

    def test_githubs_refusal_exits_1_and_the_job_can_try_again(self):
        self.answered("yes")
        self.repos(POST={"error": "gh: Resource not accessible (HTTP 403)"})
        rc, out = self.create()
        self.assertEqual(rc, 1)
        self.assertIn("HTTP 403", out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "qualifying")
        self.repos()
        self.assertEqual(self.create()[0], 0)

    def test_the_hub_lane_is_refused(self):
        for lane, settings_lane in (("hub", "hub"), ("hub", "personal"), ("personal", "hub")):
            self.start(lane, settings_lane)
            self.refused(self.ask(), "hub lane")
            self.refused(self.create(), "hub lane")
        self.assertEqual(self.w.questions, [])

    def test_ask_refuses_what_create_would(self):
        self.repos(me__launcher={"full_name": "me/launcher", "private": True, "description": None,
                                 "default_branch": "main", "sha": "b" * 40}, me__odd={"error": "gh: Oops (HTTP 500)"})
        self.refused(self.ask(), "already exists")
        self.refused(self.ask("odd"), "500")
        self.refused(self.ask("acme/launcher"), "acme")
        self.refused(self.job("new-repo", "ask", "--name", "x", "--why", " "), "--why")
        self.start("personal", github={"default": None})
        self.refused(self.ask(), "github.default")
        self.assertEqual(self.w.questions, [])

    def test_other_roles_and_states_are_refused(self):
        self.answered("yes")
        for role in jobcli.ROLE_CMDS:
            if role != "qualifier":
                self.refused(self.create(role=role), "may not run")
                self.refused(self.ask(role=role), "may not run")
        for state in ("draft", "awaiting_approval", "approved", "building", "done"):
            self.w.jobs[self.jid]["state"] = state
            self.refused(self.create(), "qualifying")
            self.refused(self.ask("other"), "qualifying")

    def test_plain_ask_cannot_post_the_question(self):
        for text in (self.PREFIX, "  new repo: x"):
            self.refused(self.job("ask", "--text", text), "new-repo ask")
        self.assertEqual(self.w.questions, [])


class ResumeTest(CommandCase):
    """`create` again after a run that died between the POST and the "created" entry."""

    def setUp(self):
        super().setUp()
        self.answered("yes")

    def left_over(self, **over):
        self.repos(me__launcher={"full_name": "me/launcher", "private": True, "default_branch": "main", "sha": "b" * 40,
                                 "description": "Created by opsctl job " + self.jid,
                                 "html_url": "https://github.com/me/launcher", **over})

    def created(self):
        return [t for t in self.entries() if "created https://github.com/me/launcher" in t]

    def test_the_second_run_finishes_without_a_second_post(self):
        self.left_over()
        for _ in range(2):
            rc, out = self.create()
            self.assertEqual(rc, 0, out)
            self.assertIn("--repo me/launcher", out)
            self.assertEqual(self.posts(), [])
            self.assertEqual(len(self.created()), 1)
        self.assertIn("b" * 40, self.created()[0])

    def test_a_run_that_died_before_the_created_entry_is_finished(self):
        real = self.hub.progress

        def dies_after_the_post(*a, **kw):
            if self.posts():
                raise HubError("internal", 500, {})
            return real(*a, **kw)
        self.hub.progress = dies_after_the_post
        self.assertEqual(self.create()[0], 1)
        self.assertEqual(self.created(), [])
        self.hub.progress = real
        self.assertEqual(self.create()[0], 0)
        self.assertEqual((len(self.posts()), len(self.created()), len(self.entries())), (1, 1, 2))

    def test_the_rename_to_main_is_finished_too(self):
        self.left_over(default_branch="master")
        self.assertEqual(self.create()[0], 0)
        self.assertEqual([a[3] for a in self.posts()], ["repos/me/launcher/branches/master/rename"])

    def test_no_commit_on_main_is_an_error_not_a_created_repo(self):
        self.left_over(sha=None)
        rc, out = self.create()
        self.assertEqual(rc, 1)
        self.assertIn("409", out)
        self.assertEqual(self.created(), [])

    def test_a_repo_this_job_did_not_make_is_refused(self):
        for over in ({"description": None}, {"description": "Created by opsctl job " + self.jid + "9"},
                     {"private": False}, {"full_name": "me/renamed"}):
            self.left_over(**over)
            self.refused(self.create(), "already exists")

    def test_a_left_over_repo_still_needs_the_approval(self):
        self.answered("no")
        self.left_over()
        self.refused(self.create(), "has not approved")


class OwnerOnlyTest(test_listener.Case):
    """Nobody but the owner answers a NEW REPO question."""
    TEXT = 'NEW REPO: create the private GitHub repo me/launcher? Its code. Answer "yes" to approve this exact name.'

    def cli(self, cli, role, jid, *argv):
        out = io.StringIO()
        env = {"OPSCTL_ROLE": role, "OPSCTL_JOB_ID": jid, "OPSCTL_STATE_DIR": self.sd,
               "OPSCTL_SETTINGS": self.tmp.name + "/none.json"}
        return cli.main(list(argv), env=env, hub=self.hub, out=out), out.getvalue()

    def asked(self, **job):
        jid = self.qualifying(**job)
        self.hub.claim_stage("qualifying")
        self.hub.ask(jid, self.TEXT)
        return jid, self.w.questions[-1]

    def test_steven_may_not_answer_it(self):
        jid, q = self.asked()
        rc, out = self.cli(jobcli, "steven", jid, "answer", "--question", q["id"], "--text", "yes")
        self.assertEqual(rc, 2, out)
        self.assertIn("owner", out)
        self.assertIsNone(q["answer"])

    def test_the_project_manager_may_not_answer_it(self):
        pid = self.w.create_project("personal", "Big", ["me/app"])
        self.w.projects[pid]["drive"] = "auto"
        plan = self.w.create_job("personal", "me/app", "Plan", "p", project_id=pid, project_role="plan")
        _, q = self.asked(project_id=pid, project_role="section")
        rc, out = self.cli(projectcli, "manager", plan, "answer", "--question", q["id"], "--text", "yes")
        self.assertEqual(rc, 2, out)
        self.assertIn("owner", out)
        self.assertIsNone(q["answer"])

    def test_steven_may_not_raise_one_as_a_helpmee(self):
        jid = self.approved()
        self.hub.claim_stage("approved")
        rc, out = self.cli(jobcli, "steven", jid, "helpmee", "--text", self.TEXT)
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.w.questions, [])

    def launched(self, *more):
        jid = self.qualifying()

        def asks(a):
            a.hub.ask(jid, self.TEXT)
            self.w.questions.extend(dict(self.w.questions[0], id="q-more", text=text) for text in more)
        self.launcher = ScriptLauncher(self.hub, [("qualifier", asks, 3), ("bigbosssteven", None, 3)])
        self.L = self.make(launcher=self.launcher)
        self.run_for(300)
        self.assertIsNone(self.w.questions[0]["answer"])
        return [c.stdin for c, _ in self.launcher.launched[1:]]

    def test_the_listener_starts_no_steven_on_it(self):
        self.assertEqual(self.launched(), [])

    def test_steven_is_started_on_the_ordinary_question_only(self):
        prompt, = self.launched("Which colour should the toggle be?")
        judge = prompt.split("open questions (judge them")[1].split("## Questions left")[0]
        self.assertIn("Which colour", judge)
        self.assertNotIn("NEW REPO", judge)


class PromptTest(unittest.TestCase):
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def read(self, name):
        with open(os.path.join(self.ROOT, "agents", name + ".md")) as f:
            return " ".join(f.read().split())

    def has(self, name, *wants):
        text = self.read(name)
        for want in wants:
            self.assertIn(want, text, name)

    def test_the_three_qualifier_role_prompts_teach_the_step(self):
        for name in ("qualifier", "project-qualifier", "project-planner"):
            self.has(name, "404", "opsctl job new-repo ask --name", "opsctl job new-repo create --name",
                     "the only open question", "end your turn", "On the hub lane never", "exact name or a related repo",
                     "gives another name", "`new-repo ask` again", "check workflow",
                     "change anything on GitHub, except `opsctl job new-repo create`")
        for name in ("qualifier", "project-qualifier"):
            self.has(name, "`--repo <owner/name>` to `opsctl job qualify`")
        self.has("project-planner", "in `put-sections`")

    def test_steven_and_the_manager_leave_it_to_the_owner(self):
        for name in ("bigbosssteven", "project-manager"):
            self.has(name, "`NEW REPO` question")

    def test_consoles_only_relay_the_owners_quoted_yes(self):
        for name in ("lane-console", "project-console"):
            self.has(name, "`NEW REPO` question", 'yes: "<owner\'s words>"', "owner turn")
        self.has("lane-console-events", "`NEW REPO`")

    def test_the_generated_prompts_are_up_to_date(self):
        r = subprocess.run([sys.executable, "scripts/gen_qualifiers.py", "--check"], cwd=self.ROOT, capture_output=True,
                           text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
