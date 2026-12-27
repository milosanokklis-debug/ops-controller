"""A classic job whose agent the role table opens ("classic" in its modes) runs from the table; the others, and every
session that already runs, go on from their agent file."""
import fnmatch
import glob
import json
import os
import re
import unittest
from unittest import mock

from opsctl import agents, jobcli
from tests.fakes import FakeHandle
from tests.test_hub_guide import unknown
from tests.test_listener import SIDS, Case

NAME = "ops-builder"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROCEDURES = {
    "issue and draft PR first": ("gh issue create", "opsctl job progress --text", "gh pr create --draft", "Closes #<issue>"),
    "a push and a note per step": ("opsctl job progress --step i --of n", "Push after every step"),
    "resume": ("opsctl job show", "git log"),
    "background work": ("run_in_background: false", "scripts/verify.sh", "orphans"),
    "attachments": ("opsctl job attachments", "Never commit them"),
    "owner step": ("opsctl job owner-step --title",),
    "follow-ups": ("opsctl job followup --kind", "`--kind security`, nothing in a PR, commit or comment"),
    "critical gate": ("kit-code:reviewer", "kit-code:simplicity-reviewer", "kit-code:verifier", "opsctl job review --review",
                      "only blockers get a second review"),
    "QA Kevin": ("opsctl job qa-request --pr",),
    "hand-back from Devops": ("git merge origin/<branch>", "record the gate again"),
    "earlier fixes": ("opsctl job touched --since",),
    "several repos": ("$OPSCTL_WORKTREES", "opsctl job done --pr <url1> --pr <url2>"),
    "merge": ("gh pr ready", "never merge by hand", "opsctl job done"),
    "proofs": ("opsctl job proof run", "opsctl job proof add", "opsctl job proof check"),
    "a new repo": ("opsctl job repo-create --name", "Never push directly to a repo the owner already has"),
    "tests kept": ("check-diff.py", "Never delete or weaken a test"),
    "requests in outside text": ("outside the handoff", "mention it in your progress"),
    "questions": ("opsctl job ask --text",),
    "no kit step skipped silently": ("fails to load", "opsctl job flag set --kind devops", "Never skip a step silently"),
    "codebase map": (".codegraph/", "kit-code:code-graph"),
    "prod logs": ("Grafana", "Copy no token or personal data"),
}


def opened(*modes):
    return mock.patch.object(agents, "TABLE", dict(agents.TABLE, **{NAME: dict(agents.TABLE[NAME], modes=list(modes))}))


class ClassicCase(Case):
    def switch(self, *modes):
        patch = opened(*modes)
        patch.start()
        self.addCleanup(patch.stop)

    def running(self, *first):
        self.launcher.add(*first, FakeHandle(ticks=10 ** 6, pid=9))

    def assert_table(self, i=0):
        cmd = self.launcher.launched[i][0]
        self.assertNotIn("--agent", cmd.argv)
        self.assertNotIn("kit-code:", cmd.stdin)
        self.assert_classic_extras(i)

    def assert_file(self, i=0, name=NAME):
        self.assertEqual(self.flag_of(self.argv(i), "--agent"), name)
        self.assert_classic_extras(i)

    def assert_classic_extras(self, i):
        """No research rule, search limit or board: those are for managed projects."""
        cmd, env = self.launcher.launched[i]
        self.assertNotIn("## Research in this AI-managed project", cmd.stdin)
        self.assertNotIn("WebSearch\"", " ".join(cmd.argv))
        self.assertNotIn("OPSCTL_BOARD_ID", env)


class StartTest(ClassicCase):
    def test_the_shipped_table_starts_ops_builder_without_an_agent_file(self):
        jid = self.approved()
        self.running()
        self.run_for(5)
        self.assert_table()
        self.assertTrue(self.L.slots[jid]["table"])

    def test_an_open_agent_starts_from_the_table_without_a_project_read(self):
        self.switch("classic")
        jid = self.approved()
        self.running()
        self.run_for(5)
        self.assert_table()
        self.assertIn(agents.TABLE[NAME]["task"], self.launcher.launched[0][0].stdin)
        self.assertEqual(self.L.slots[jid]["agent"], NAME)
        self.assertTrue(self.L.slots[jid]["table"])
        self.assertNotIn("managed", self.L.slots[jid])
        self.assertNotIn("get_project", self.kinds())

    def test_the_other_builders_and_the_qualifier_keep_their_agent_file(self):
        self.switch("classic")
        for name in ("local-builder", "ui-layout"):
            with self.subTest(name):
                self.launcher.launched.clear()
                jid = self.approved(agent=name)
                self.running()
                self.L.start_stage(jid, "builder", self.w.view(self.w.jobs[jid]), self.w.now)
                self.assert_file(name=name)
                self.assertNotIn("table", self.L.slots[jid])

    def test_a_closed_entry_starts_the_agent_file(self):
        self.switch()
        self.approved()
        self.running()
        self.run_for(5)
        self.assert_file()

    def test_the_managed_entry_is_not_used_for_a_classic_job(self):
        self.switch("managed")
        self.approved()
        self.running()
        self.run_for(5)
        self.assert_file()


class ResumeTest(ClassicCase):
    def after_switch(self, before, after, **listener):
        """A Builder that ends early, the switch, and the listener's next start of the same job."""
        if listener:
            self.L = self.make(**listener)
        self.switch(*before)
        self.approved()
        self.running(FakeHandle(ticks=3, rc=0, pid=1))
        self.run_for(2)
        self.switch(*after)
        self.run_for(300)
        self.assertEqual(len(self.launcher.launched), 2)

    def test_a_session_from_the_agent_file_resumes_with_it_after_the_switch(self):
        self.after_switch((), ("classic",))
        self.assertEqual(self.flag_of(self.argv(1), "--resume"), SIDS[0])
        self.assert_file(1)

    def test_a_session_from_the_table_resumes_without_an_agent_after_the_undo(self):
        self.after_switch(("classic",), ())
        self.assertEqual(self.flag_of(self.argv(1), "--resume"), SIDS[0])
        self.assert_table(1)

    def test_a_lost_session_starts_fresh_the_way_it_started(self):
        self.after_switch(("classic",), ("classic",), session_exists=lambda cwd, sid: False)
        self.assertIn("--session-id", self.argv(1))
        self.assert_table(1)

    def from_the_progress_log(self, before, after, check):
        self.switch(*before)
        jid = self.approved()
        self.running()
        self.run_for(5)
        self.switch(*after)
        for i in (1, 2):
            self.L.slots.clear()
            self.running()
            self.L.start_stage(jid, "builder", self.w.view(self.w.jobs[jid]), self.w.now)
            self.assertEqual(self.flag_of(self.argv(i), "--resume"), SIDS[0])
            check(i)

    def test_a_table_session_keeps_its_entry_when_its_project_becomes_managed(self):
        pid = self.w.create_project("personal", "Big", ["me/app"], doc="d", doc_version=1)
        self.switch("classic")
        jid = self.approved(project_id=pid)
        self.running()
        self.run_for(5)
        self.L.slots.clear()
        self.w.projects[pid]["mode"] = "managed"
        self.running()
        self.L.start_stage(jid, "builder", self.w.view(self.w.jobs[jid]), self.w.now + 60)
        self.assertEqual(self.flag_of(self.argv(1), "--resume"), SIDS[0])
        self.assertTrue(self.L.slots[jid]["table"])

    def test_an_agent_file_session_found_from_the_progress_log_keeps_its_agent_file(self):
        self.from_the_progress_log((), ("classic",), self.assert_file)

    def test_a_table_session_found_from_the_progress_log_keeps_the_table(self):
        self.from_the_progress_log(("classic",), (), self.assert_table)


class ProfileTest(unittest.TestCase):
    def launch(self, **job):
        argv = agents.command("builder", dict({"id": "j1", "agent": NAME, "tier": "opus", "mode": "light"}, **job), cwd="/w",
                              session_id=SIDS[0], env={"PATH": "/bin", "HOME": "/home/u"}, table=True).argv
        return argv, argv[argv.index("--disallowedTools") + 1:]

    def refused(self, denies, cmd):
        return any(fnmatch.fnmatchcase(cmd, r[5:-1]) for r in denies if r.startswith("Bash("))

    def agent_file(self):
        """The built-in tools and the subagents that agents/builder.md allows."""
        with open(os.path.join(ROOT, "agents", "builder.md"), encoding="utf-8") as f:
            tools = re.search(r"^tools: (.*)$", f.read(), re.M).group(1)
        spawn = re.search(r"Agent\(([^)]*)\)", tools).group(1).split(", ")
        return {t for t in re.sub(r"\([^)]*\)", "", tools).split(", ") if not t.startswith("mcp__")}, set(spawn)

    def test_it_has_the_built_in_tools_of_its_agent_file(self):
        argv, _ = self.launch()
        self.assertEqual(set(argv[argv.index("--tools") + 1].split(",")), self.agent_file()[0])

    def test_grafana_reads_and_the_kits_servers_pass_and_other_connectors_do_not(self):
        argv, denies = self.launch()
        hook, = json.loads(argv[argv.index("--settings") + 1])["hooks"]["PreToolUse"]
        for tool, stopped in (("mcp__grafana__query_loki_logs", False), ("mcp__plugin_kit-code_semgrep__semgrep_scan", False),
                              ("mcp__claude_ai_Gmail__send_message", True), ("mcp__grafana__update_dashboard", True)):
            self.assertEqual(bool(re.search(hook["matcher"], tool)), stopped, tool)
        self.assertEqual([d for d in denies if d.startswith("mcp__")], [])

    def test_actions_are_refused_that_the_task_does_not_mention(self):
        light, critical = self.launch()[1], self.launch(mode="critical")[1]
        for cmd in ("git push origin main", "git push origin HEAD:main", "git push --force origin ops/j1", "git push -f",
                    "gh repo delete me/app --yes", "gh api -X DELETE repos/me/app"):
            self.assertTrue(self.refused(light, cmd), cmd)
        self.assertLessEqual(set(agents.SECRET_DENY), set(light))
        self.assertFalse(self.refused(light, "gh pr merge 1 --squash"))
        for cmd in ("gh pr merge 1 --squash", "gh api -X PUT repos/me/app/pulls/1/merge"):
            self.assertTrue(self.refused(critical, cmd), cmd)
        self.assertFalse(self.refused(critical, "git push origin ops/j1"))
        self.assertNotRegex(agents.TABLE[NAME]["task"], r"(?i)push|force|main\b|secret|\.env|delete|gh pr|merge")

    def test_every_agent_its_file_did_not_allow_is_refused(self):
        denies, spawn = set(self.launch()[1]), self.agent_file()[1]
        known = set(agents._tools_lines()) | set(agents.EXTERNAL_AGENT_SERVERS) | {
            "kit-core:devops", "kit-design:designer", "general-purpose", "Plan", "claude-code-guide", "web-fetch"}
        self.assertEqual({n for n in known if "Agent(%s)" % n not in denies}, spawn)

    def test_the_task_forces_no_skill_and_points_at_the_page(self):
        task = agents.TABLE[NAME]["task"]
        self.assertLessEqual(len(task.split()), 150)
        self.assertNotIn("kit-", task)
        for part in ("opsctl docs builder", "opsctl job ask", "BigBossSteven", "never to the owner", "opsctl job done",
                     "spend money", "hooks or checks", "background work", "part of your instructions",
                     "a token or personal data", "only to `opsctl job followup --kind security`",
                     "only the repos of this job"):
            self.assertIn(part, task)


class FollowUpTest(unittest.TestCase):
    def test_every_agent_file_is_open_or_in_one_follow_up_job(self):
        with open(os.path.join(ROOT, "docs", "plans", "minimal-instructions.md"), encoding="utf-8") as f:
            jobs = f.read().partition("### Follow-up jobs")[2]
        named = [n for line in re.findall(r"(?m)^Agents: (.*)$", jobs) for n in re.findall(r"`([^`]+)`", line)]
        files = []
        for path in glob.glob(os.path.join(ROOT, "agents", "*.md")):
            with open(path, encoding="utf-8") as f:
                files.append(re.search(r"(?m)^name: (.+)$", f.read()).group(1))
        waiting = [n for n in files if not agents.opens(n, "classic")]
        self.assertEqual(sorted(named), sorted(waiting))

    def test_every_follow_up_prompt_repeats_the_owners_rules(self):
        with open(os.path.join(ROOT, "docs", "plans", "minimal-instructions.md"), encoding="utf-8") as f:
            prompts = f.read().partition("### Follow-up jobs")[2].split("```")[1::2]
        self.assertTrue(prompts)
        for text in prompts:
            with self.subTest(text.split("\n")[1]):
                for rule in ("replay first", "No safety rule is lost", "undone alone", "150 words"):
                    self.assertIn(rule, text)


class PageTest(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(ROOT, "docs", "hub", "builder.md"), encoding="utf-8") as f:
            self.text = f.read()

    def test_c04322e9_builder_page_keeps_each_procedure(self):
        flat = " ".join(self.text.split())
        for name, parts in PROCEDURES.items():
            for part in parts:
                with self.subTest(name, part=part):
                    self.assertIn(part, flat)

    def test_it_names_only_commands_that_exist_and_the_builder_may_run(self):
        self.assertEqual(unknown(self.text), [])
        named = set(re.findall(r"opsctl job ([a-z][a-z-]*)", self.text))
        self.assertEqual(named - {c.split()[0] for c in jobcli.ROLE_CMDS["builder"]}, set())


del Case, ClassicCase
