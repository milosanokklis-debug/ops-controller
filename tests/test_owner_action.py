"""`opsctl job owner-action`: an agent asks for one of the two steps the owner finishes on the site, and the refusal of
an owner step or helpmee that would send him to a terminal for them (opsctl/jobcli.py)."""
import functools
import io
import os
import unittest
from unittest import mock

from opsctl import attachments, branch_repair, jobcli, lane_mcp, settings
from opsctl.hub import CliHub, HubError
from tests.memhub3 import World
from tests.test_branch_repair import BRANCH, RepairCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY_SERVER = {"lane-fake": {"auth": "key", "url": "https://mcp.example/x"}, "lane-login": {"auth": "login", "url": "https://mcp.example/y"}}


class Case(RepairCase):
    def setUp(self):
        super().setUp()
        self.w = World()
        self.hub = self.w.device("d1", "hub")
        self.jid = self.w.create_job("hub", "me/app", "Add mail", "Add it", state="building", related_repos=["me/site"])
        self.hub.ask_branch_repair = mock.Mock(return_value={"id": "r1"})
        self.env = dict(self.env, OPSCTL_JOB_ID=self.jid, OPS_PLANNER_URL="https://planner.example")
        for p in (mock.patch.object(branch_repair, "clone", functools.partial(branch_repair.clone, url=lambda repo: self.remote)),
                  mock.patch.object(branch_repair, "branch_of", lambda job_id: BRANCH if job_id == self.jid else "ops/other"),
                  mock.patch.object(lane_mcp, "servers", lambda env: KEY_SERVER)):
            p.start()
            self.addCleanup(p.stop)

    def job(self, *argv, role="builder"):
        out = io.StringIO()
        rc = jobcli.main(list(argv), env=dict(self.env, OPSCTL_ROLE=role), hub=self.hub, out=out)
        return rc, out.getvalue()

    def repair(self, repo="me/app", to=None, why="A test file was committed", role="builder"):
        return self.job("owner-action", "branch-repair", "--repo", repo, "--to", to or self.one[:10], "--why", why, role=role)

    def credential(self, name=attachments.ROW, why="Job files cannot be read", role="builder"):
        return self.job("owner-action", "credential", "--name", name, "--why", why, role=role)

    def helpmee(self):
        f = self.w.active_flag(self.jid, "helpmee")
        return f and f["reason"]


class BranchRepairAsk(Case):
    def test_the_ask_holds_what_github_says(self):
        for role in ("builder", "devops"):
            rc, out = self.repair(role=role)
            self.assertEqual(rc, 0, out)
            self.assertIn("end your turn", out)
            self.hub.ask_branch_repair.assert_called_with(self.jid, {
                "repo": "me/app", "tip": self.three, "target": self.one, "why": "A test file was committed",
                "commits": [{"sha": self.three, "subject": "three"}, {"sha": self.two, "subject": "two"}]})
        self.assertEqual(self.refs()["refs/heads/" + BRANCH], self.three)

    def test_a_related_repo_is_one_of_the_jobs_and_any_other_is_refused(self):
        self.assertEqual(self.repair(repo="Me/Site")[0], 0)
        self.assertEqual(self.hub.ask_branch_repair.call_args[0][1]["repo"], "me/site")
        self.hub.ask_branch_repair.reset_mock()
        rc, out = self.repair(repo="me/other")
        self.assertEqual(rc, 2)
        self.assertIn("me/other", out)
        for kw in ({"to": "main"}, {"to": self.three}, {"why": "  "}, {"why": "token ghp_" + "x" * 36}, {"why": "x" * 1001}):
            self.assertEqual(self.repair(**kw)[0], 2, kw)
        self.hub.ask_branch_repair.assert_not_called()

    def test_an_old_hub_is_not_available_yet(self):
        self.hub.ask_branch_repair.side_effect = HubError("404 not_found", 404)
        rc, out = self.repair()
        self.assertEqual(rc, 1)
        self.assertIn("v3.110", out)

    def test_the_client_posts_it_to_the_job(self):
        hub = CliHub(cli="ops-hub", env={})
        with mock.patch.object(hub, "_ok", return_value=(201, {"id": "r1"})) as ok:
            self.assertEqual(hub.ask_branch_repair("j1", {"repo": "me/app"}), {"id": "r1"})
        ok.assert_called_once_with("POST", "/jobs/j1/branch-repairs", {"repo": "me/app"})


class CredentialAsk(Case):
    def test_the_ask_is_a_helpmee_the_site_links_to_its_row(self):
        for name in (attachments.ROW, "lane-fake"):
            self.w._clear_flag(self.jid, "helpmee", "hub")
            rc, out = self.credential(name)
            self.assertEqual(rc, 0, out)
            self.assertIn("end your turn", out)
            self.assertTrue(self.helpmee().startswith("connection %s: Job files cannot be read" % name), self.helpmee())
            self.assertIn("Connections page", self.helpmee())
        self.assertEqual(self.credential("lane-fake")[0], 0, "the same ask again")

    def test_a_name_the_site_takes_no_value_for_is_refused(self):
        for kw in ({"name": "lane-login"}, {"name": "github:me"}, {"why": "API_KEY=abc123"}, {"why": " "}):
            self.assertEqual(self.credential(**kw)[0], 2, kw)
        settings_off = dict(self.env, OPSCTL_KEYCHAIN="off")
        with mock.patch.object(self, "env", settings_off):
            self.assertEqual(self.credential()[0], 2)
        self.assertIsNone(self.helpmee())

    def test_an_ask_the_hub_dropped_for_another_is_told(self):
        self.hub.set_flag(self.jid, "helpmee", "Pay the bill")
        rc, out = self.credential()
        self.assertEqual(rc, 1)
        self.assertIn("ask again", out)


class Refusals(Case):
    TERMINAL = {"opsctl planner-token set": "owner-action credential --name planner-access",
                "OPSCTL_INSTANCE=hub opsctl connections key lane-fake": "owner-action credential --name",
                "git push --force origin abc:ops/x": "owner-action branch-repair",
                "git push --force-with-lease=ops/x:abc \\\n  origin def:ops/x": "owner-action branch-repair",
                "git -C /srv/app push -f": "owner-action branch-repair",
                "git push origin +abc:ops/x": "owner-action branch-repair",
                "force-push the branch back": "owner-action branch-repair"}

    def step(self, steps, title="Fix it", blocks="The job waits"):
        path = os.path.join(self.dir, "steps.md")
        with open(path, "w") as f:
            f.write(steps)
        return self.job("owner-step", "--title", title, "--steps-file", path, "--blocks", blocks)

    def test_a_terminal_step_names_the_action_instead(self):
        for text, action in self.TERMINAL.items():
            for rc, out in (self.step("1. Run `%s`" % text), self.step("1. Do it", title=text.replace("\\\n", "")),
                            self.job("flag", "set", "--kind", "helpmee", "--reason", "Please run " + text, role="devops")):
                self.assertEqual(rc, 2, text)
                self.assertIn(action, out)
        self.assertEqual(self.w.owner_todos, [])
        self.assertIsNone(self.helpmee())

    def test_other_steps_and_flags_still_pass(self):
        for text in ("1. Open Settings, Branches and switch off Allow force pushes", "1. Run `git push origin main`",
                     "1. Copy the connection's API key from the dashboard"):
            self.assertEqual(self.step(text, title=text[3:30])[0], 0, text)
        self.assertEqual(self.job("flag", "set", "--kind", "devops", "--reason", "git push --force was refused")[0], 0)


class Roles(Case):
    def test_only_builder_and_devops_ask(self):
        for role in jobcli.ROLE_CMDS:
            for ask in (self.repair, self.credential):
                self.assertEqual(ask(role=role)[0], 0 if role in ("builder", "devops") else 2, role)

    def test_the_agents_know_the_command(self):
        for name in ("shared/hub-builder", "builder", "local-builder", "agent-maker", "agent-researcher", "devops", "ui-tokens",
                     "ui-components", "ui-layout", "ui-state", "ui-qa"):
            with open(os.path.join(ROOT, "agents", name + ".md"), encoding="utf-8") as f:
                self.assertIn("opsctl job owner-action", f.read(), name)

    def test_hints_send_nobody_to_a_terminal(self):
        with mock.patch.object(attachments, "creds", lambda env, run=None: None):
            why = attachments.site(self.env, settings.load(self.env))[2]
        self.assertIn("owner-action credential --name planner-access", why)
        self.assertNotIn("planner-token set", why)


if __name__ == "__main__":
    unittest.main()
