"""docs/workflow.json, the data of the website's Workflow page, is generated and must match its sources."""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

from opsctl import agents, jobcli, pmcli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "gen_workflow.py")
DOC = os.path.join("docs", "workflow.json")
GUIDE = os.path.join("docs", "hub", "guide.md")
SECRETS_RULE = "Read(~/.config/ops/**)"
SECRETS = "Read the hub's secrets file"
SESSION = "00000000-0000-0000-0000-000000000000"


class WorkflowCase(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("gen_workflow", SCRIPT)
        self.gen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.gen)

    def check(self, root=ROOT):
        """(exit code, stderr) of `gen_workflow.py --check`."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = self.gen.main(["--check", "--root", root])
        return code, err.getvalue()

    def view(self, name="today"):
        return next(v for v in self.gen.build(ROOT)["views"] if v["id"] == name)

    def role(self, role, view="today"):
        return next(r for r in self.view(view)["roles"] if r["id"] == role)


class CheckTest(WorkflowCase):
    def test_the_committed_file_is_current(self):
        self.assertEqual(self.check(), (0, ""))

    def test_a_changed_model_is_stale(self):
        with mock.patch.dict(agents.ROLES, {"devops": ("devops", "opus")}):
            code, err = self.check()
        self.assertEqual(code, 1)
        self.assertIn("python3 scripts/gen_workflow.py", err)

    def test_a_removed_command_is_stale(self):
        with mock.patch.dict(jobcli.ROLE_CMDS, {"steven": jobcli.ROLE_CMDS["steven"] - {"answer"}}):
            self.assertEqual(self.check()[0], 1)

    def test_a_changed_guide_line_is_stale_and_the_script_repairs_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            for d in ("agents", "docs", "opsctl", os.path.join("plugins", "kit-code", "agents")):
                shutil.copytree(os.path.join(ROOT, d), os.path.join(tmp, d))
            self.assertEqual(self.check(tmp)[0], 0)
            path = os.path.join(tmp, GUIDE)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(text.replace("- Devops: fixes", "- Devops: quickly fixes"))
            self.assertEqual(self.check(tmp)[0], 1)
            self.assertEqual(self.gen.main(["--root", tmp]), 0)
            self.assertEqual(self.check(tmp)[0], 0)
            with open(os.path.join(tmp, DOC), encoding="utf-8") as f:
                self.assertIn("Quickly fixes", f.read())


class ViewsTest(WorkflowCase):
    def test_steps_arrows_and_actors_point_at_what_exists(self):
        for view in self.gen.build(ROOT)["views"]:
            steps = [s["id"] for s in view["steps"]]
            roles = [r["id"] for r in view["roles"]]
            self.assertEqual(len(steps), len(set(steps)))
            for s in view["steps"]:
                self.assertIn(s["actor"], roles + ["owner", "system"], s["id"])
                self.assertIn(s["lane"], ("main", "side"))
                self.assertIn(s["status"], ("built", "planned"))
            for a in view["arrows"]:
                self.assertIn(a["from"], steps)
                self.assertIn(a["to"], steps)
                self.assertTrue(a["label"].strip())
            self.assertEqual({s["actor"] for s in view["steps"]} - {"owner", "system"}, set(roles))

    def test_every_listener_role_is_shown_or_left_out_with_a_reason(self):
        shown = {r["id"] for r in self.view()["roles"]}
        left_out = self.gen.NOT_SHOWN
        self.assertEqual(set(agents.ROLES), (shown & set(agents.ROLES)) | set(left_out))
        self.assertFalse(shown & set(left_out))
        self.assertTrue(all(reason.strip() for reason in left_out.values()))

    def test_an_arrow_to_a_missing_step_is_refused(self):
        with mock.patch.object(self.gen, "TODAY_ARROWS", self.gen.TODAY_ARROWS + [("build", "nowhere", "x")]):
            with self.assertRaisesRegex(ValueError, "nowhere"):
                self.gen.build(ROOT)

    def test_the_owner_is_reached_by_approval_question_and_help(self):
        owner = {s["id"] for s in self.view()["steps"] if s["actor"] == "owner"}
        self.assertLessEqual({"request", "approve", "owner-question", "owner-help"}, owner)

    def test_started_by_is_the_labels_of_the_arrows_into_the_role(self):
        view = self.view()
        for role in view["roles"]:
            mine = {s["id"] for s in view["steps"] if s["actor"] == role["id"]}
            want = [a["label"] for a in view["arrows"] if a["to"] in mine and a["from"] not in mine]
            self.assertEqual(role["started_by"], list(dict.fromkeys(want)))
            self.assertTrue(want, role["id"])


class RoleTest(WorkflowCase):
    def test_model(self):
        self.assertEqual(self.role("devops")["model"], "Sonnet")
        self.assertEqual(self.role("qa-kevin")["model"], "Opus")
        self.assertEqual(self.role("builder")["model"], "Opus or Sonnet, by the job")
        self.assertEqual(self.role("verifier")["model"], "Opus")

    def test_role_texts_are_plain_words(self):
        for view in self.gen.build(ROOT)["views"]:
            for r in view["roles"]:
                text = " ".join([r["task"] or ""] + r["may"] + r["may_not"] + r["started_by"])
                self.assertIsNone(re.search(r"`|opsctl|--\w|\w/\w", text), text)

    def test_no_role_may_read_secrets_when_its_rules_forbid_it(self):
        for role in agents.ROLES:
            if role in self.gen.NOT_SHOWN:
                continue
            deny = self.gen.classic_facts(ROOT, role).deny
            self.assertTrue(deny, role)
            r = self.role(role)
            self.assertEqual(SECRETS in r["may"], SECRETS_RULE not in deny, role)
            self.assertEqual(SECRETS in r["may_not"], SECRETS_RULE in deny, role)
        self.assertIn(SECRETS, self.role("builder")["may_not"])

    def test_capabilities_follow_commands_tools_and_deny_rules(self):
        facts = self.gen.Facts
        may, may_not = self.gen.permissions(facts({"answer"}, ["Read", "Bash"], []))
        self.assertIn("Answer other agents' questions", may)
        self.assertNotIn("Change code", may + may_not)  # no edit tool, but a shell that may push: nothing settles it
        self.assertIn("Restart a stopped job", may_not)
        self.assertNotIn("Merge a pull request", may_not)  # nothing forbids it, so the page does not say so
        may, may_not = self.gen.permissions(facts({"review", "done"}, None, agents.MERGE_DENY))
        self.assertIn("Change code", may)
        self.assertIn("Merge a pull request", may)
        self.assertNotIn("Merge a pull request", may_not)
        self.assertIn("Merge a pull request", self.gen.permissions(facts(set(), None, agents.MERGE_DENY))[1])
        self.assertIn("Change code", self.gen.permissions(facts(set(), ["Read"], []))[1])
        self.assertIn("Change code", self.gen.permissions(facts(set(), None, ["Bash(git push*)"]))[1])

        self.assertNotIn("Change code", sum(self.gen.permissions(facts(set(), None, ["Edit"])), []))

    def test_a_role_without_commands_of_its_own_is_not_said_to_lack_one(self):
        may, may_not = self.gen.permissions(self.gen.Facts(None, None, agents.REPO_DENY))
        self.assertNotIn("Create a new repository", may + may_not)
        self.assertNotIn("Create a new repository", self.role("verifier")["may_not"])  # it runs as the Builder

    def test_a_failed_final_test_starts_a_new_plan(self):
        found = "The test finds a problem, which becomes a fix job"
        self.assertIn(found, self.role("qualifier")["started_by"])
        self.assertNotIn(found, self.role("builder")["started_by"])

    def test_every_command_and_rule_a_capability_names_is_a_real_one(self):
        known = set().union(*jobcli.ROLE_CMDS.values()) | {"ask owner"} | {"pm " + a for a in pmcli.ACTIONS}
        rules = agents.AUDIT_DENY + agents.MANAGER_DENY + agents.SECRET_DENY + agents.REPO_DENY
        for cap in self.gen.CAPABILITIES:
            self.assertLessEqual(set(cap.commands), known, cap.text)
            self.assertLessEqual(set(cap.denied_by), set(rules), cap.text)

    def test_who_reaches_the_owner_directly(self):
        ask = "Ask you for a decision or a step only you can do"
        for role in ("qualifier", "steven", "devops", "builder", "taskmaster"):
            self.assertIn(ask, self.role(role)["may"], role)
        self.assertIn(ask, self.role("qa-kevin")["may_not"])

    def test_every_role_of_today_may_do_something(self):
        for r in self.view()["roles"]:
            self.assertIn("Read the code and run its checks", r["may"], r["id"])

    def test_only_the_owner_approves(self):
        for r in self.view()["roles"]:
            self.assertNotIn("Approve a plan you follow yourself", r["may"])
            self.assertEqual("Approve the plan of an automatic job" in r["may"], r["id"] == "pm")

    def test_the_builder_is_described_by_the_table_entry_that_starts_it(self):
        entry = agents.opens("ops-builder", "classic")
        argv = agents.command("builder", {}, ROOT, session_id=SESSION, table=True).argv
        facts = self.gen.classic_facts(ROOT, "builder")
        self.assertEqual(",".join(facts.tools), argv[argv.index("--tools") + 1])
        self.assertEqual(facts.deny, argv[argv.index("--disallowedTools") + 1:])
        r = self.role("builder")
        self.assertEqual(r["source"], "opsctl/roles.json")
        self.assertTrue(r["task"] and entry["task"].startswith(r["task"]))
        with mock.patch.dict(entry, {"tools": ["Read"]}):
            self.assertIn("Read the code and run its checks", self.role("builder")["may_not"])

    def test_the_builder_is_described_by_its_agent_file_when_the_table_does_not_start_it(self):
        with mock.patch.dict(agents.TABLE, {"ops-builder": dict(agents.TABLE["ops-builder"], modes=[])}):
            r = self.role("builder")
        self.assertEqual(r["source"], "agents/builder.md")
        self.assertIn("Builds the approved handoff", r["task"])

    def test_the_labels_say_that_an_automatic_projects_manager_tries_first(self):
        said = {(a["from"], a["to"]) for a in self.view()["arrows"] if "its manager tries first" in a["label"]}
        self.assertEqual(said, {("plan", "question"), ("build", "question"), ("build", "fix"), ("ci", "fix")})

    def test_the_pm_goes_before_steven_and_devops(self):
        arrows = {(a["from"], a["to"]) for a in self.view()["arrows"]}
        self.assertLessEqual({("plan", "settle"), ("build", "settle"), ("ci", "settle"), ("settle", "question"),
                              ("settle", "fix"), ("settle", "build"), ("settle", "owner-help")}, arrows)
        r = self.role("pm")
        self.assertEqual((r["status"], r["model"], r["source"]), ("built", "Opus", "opsctl/roles.json"))
        for text in ("Answer other agents' questions", "Restart a stopped job",
                     "Ask you for a decision or a step only you can do"):
            self.assertIn(text, r["may"])
        for text in ("Change code", "Merge a pull request", SECRETS):
            self.assertIn(text, r["may_not"])


class ManagedTest(WorkflowCase):
    ROLES = {"pm", "project-planner", "job-planner", "builder", "devops", "qa-kevin", "taskmaster"}
    ENTRY = {"modes": ["managed"], "task": "Run the project to its goal. Log it with `opsctl job progress`.",
             "model": "opus", "tools": None, "allow": None, "deny": ["Bash(git push*)"]}

    def with_pm(self, **change):
        with mock.patch.dict(agents.TABLE, {"pm": dict(self.ENTRY, **change)}):
            return next(r for r in self.gen.managed_roles() if r["id"] == "pm")

    def test_all_seven_roles_and_both_views(self):
        self.assertEqual([v["id"] for v in self.gen.build(ROOT)["views"]], ["today", "managed"])
        self.assertEqual({r["id"] for r in self.view("managed")["roles"]}, self.ROLES)

    def test_a_role_missing_from_the_table_is_planned_and_empty(self):
        with mock.patch.dict(agents.TABLE, clear=True):
            for r in self.gen.managed_roles():
                self.assertEqual((r["status"], r["task"], r["model"], r["may"], r["may_not"]),
                                 ("planned", None, None, [], []), r["id"])

    def test_an_entry_gives_task_model_and_permissions(self):
        r = self.with_pm()
        self.assertEqual((r["task"], r["model"], r["status"]), ("Run the project to its goal.", "Opus", "built"))
        self.assertIn("Change code", r["may_not"])
        self.assertIn(SECRETS, r["may_not"])
        self.assertEqual(self.with_pm(model=None)["model"], "Opus or Sonnet, by the job")

    def test_an_entry_that_is_not_launched_yet_is_planned(self):
        r = self.with_pm(modes=[])
        self.assertEqual((r["status"], r["model"]), ("planned", "Opus"))

    def test_an_allow_list_leaves_out_every_other_tool(self):
        self.assertIn("Change code", self.with_pm(deny=[])["may"])
        self.assertIn("Change code", self.with_pm(deny=[], allow=["Read"])["may_not"])

    def test_a_table_role_the_flow_does_not_know_is_refused(self):
        with mock.patch.dict(agents.TABLE, {"scout": self.ENTRY}):
            with self.assertRaisesRegex(ValueError, "scout"):
                self.gen.build(ROOT)

    def test_a_table_role_only_for_classic_jobs_needs_no_managed_step(self):
        with mock.patch.dict(agents.TABLE, {"scout": dict(self.ENTRY, modes=["classic"])}):
            self.assertNotIn("scout", {r["id"] for r in self.view("managed")["roles"]})

    def test_a_step_is_built_only_with_code_that_exists(self):
        status = {s["id"]: s["status"] for s in self.view("managed")["steps"]}
        self.assertEqual({s for s in status if status[s] == "built"}, {"build", "ci", "merge", "question", "owner-question"})
        for bad in ("opsctl/agents.py::no_such_name", "opsctl/no_such_file.py::main"):
            steps = [("build", "x", "main", "builder", bad)]
            with mock.patch.multiple(self.gen, MANAGED_STEPS=steps, MANAGED_ARROWS=[]):
                with self.assertRaisesRegex(ValueError, "no_such"):
                    self.gen.build(ROOT)

    def test_the_deny_rules_are_the_ones_a_launch_gets(self):
        argv = agents.command("builder", {}, ROOT, session_id=SESSION, managed=True).argv
        self.assertEqual(argv[argv.index("--disallowedTools") + 1:], agents.table_deny(agents.TABLE["builder"]))


if __name__ == "__main__":
    unittest.main()
