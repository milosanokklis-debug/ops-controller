"""The search limit, saved research and light browser are on for jobs of an AI-managed project (mode "managed") only:
the listener adds a hook, a prompt block and the board id at launch and resume. Every other job launches as before."""
import json

from opsctl import agents
from opsctl.hub import HubError
from tests.fakes import FakeHandle
from tests.test_listener import SIDS, Case

try:
    from opsctl import managed, searchcap
except ImportError:
    managed = None

MARK = "## Research in this AI-managed project"


class ManagedCase(Case):
    def setUp(self):
        self.assertIsNotNone(managed, "opsctl.managed is missing")
        super().setUp()
        self.logs = []
        self.L = self.make(log=self.logs.append)

    def project(self, mode=None):
        pid = self.w.create_project("personal", "Big", ["me/app"], doc="d", doc_version=1)  # planning: never polled
        if mode:
            self.w.projects[pid]["mode"] = mode
        return pid

    def section(self, mode=None, **kw):
        return self.approved(project_id=self.project(mode), project_role="section", section_key="a", **kw)

    def start(self, n=1, **kw):
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, pid=100 + i, **kw) for i in range(n)])

    def settings(self, argv):
        self.assertLessEqual(argv.count("--settings"), 1)
        return json.loads(self.flag_of(argv, "--settings")) if "--settings" in argv else {}

    def reads(self):
        return [c for c in self.hub.calls if c[0] == "get_project"]

    def assert_managed(self, cmd, env, board):
        hook, = [h for h in self.settings(cmd.argv)["hooks"]["PreToolUse"] if h["matcher"] == "WebSearch"]
        self.assertEqual(hook, {"matcher": "WebSearch", "hooks": [{"type": "command", "command": searchcap.COMMAND}]})
        self.assertEqual(cmd.stdin.count(MARK), 1)
        for part in ("opsctl research find", "opsctl research save", "two good sources", "at most 10", "opsctl web read"):
            self.assertIn(part, cmd.stdin)
        self.assertEqual(env["OPSCTL_BOARD_ID"], board)

    def assert_classic(self, jid, role="builder"):
        """argv and prompt are what agents.command and agents.prompt give a job outside a managed project."""
        cmd, env = self.launcher.launched[0]
        job = self.w.view(self.w.jobs[jid])
        want = agents.command(role, job, cwd=cmd.cwd, session_id=SIDS[0], env=self.L.env, state_dir=self.sd,
                              text=cmd.stdin, model=self.flag_of(cmd.argv, "--model"), table=bool(agents.opens(agents.agent_name(role, job), "classic")))
        self.assertEqual(cmd.argv, want.argv)
        hooks = self.settings(cmd.argv).get("hooks", {})
        self.assertLessEqual(set(hooks), {"PreToolUse"})
        for hook in hooks.get("PreToolUse", []):
            self.assertTrue(hook["matcher"].startswith("^mcp__"), hook)
        self.assertNotIn(MARK, cmd.stdin)
        self.assertNotIn("opsctl research", cmd.stdin)
        self.assertNotIn("OPSCTL_BOARD_ID", env)


class LaunchTest(ManagedCase):
    def test_a_managed_builder_gets_the_hook_the_block_and_the_board_with_its_output_cap_kept(self):
        jid = self.section("managed")
        self.start()
        self.run_for(5)
        cmd, env = self.launcher.launched[0]
        self.assert_managed(cmd, env, self.w.jobs[jid]["project_id"])
        self.assertEqual(self.settings(cmd.argv)["bashOutputMaxChars"], agents.BUILDER_BASH_MAX_CHARS)
        self.assertEqual(len(self.reads()), 1)

    def test_the_jobs_board_id_names_the_board(self):
        jid = self.section("managed")
        self.w.jobs[jid]["board_id"] = "board-1"
        self.start()
        self.run_for(5)
        self.assertEqual(self.launcher.launched[0][1]["OPSCTL_BOARD_ID"], "board-1")

    def test_a_managed_qualifier_gets_them_too(self):
        jid = self.qualifying(project_id=self.project("managed"), project_role="section", section_key="a")
        self.start()
        self.run_for(5)
        self.assert_managed(*self.launcher.launched[0], self.w.jobs[jid]["project_id"])

    def test_a_resume_gets_them_again(self):
        jid = self.section("managed")
        self.launcher.add(FakeHandle(rc=0, pid=1))  # ends while building: the listener resumes the session
        self.start()
        self.run_for(300)
        cmd, env = self.launcher.launched[1]
        self.assertEqual(self.flag_of(cmd.argv, "--resume"), SIDS[0])
        self.assert_managed(cmd, env, self.w.jobs[jid]["project_id"])
        self.assertIn("bashOutputMaxChars", self.settings(cmd.argv))

    def test_a_per_job_helper_without_an_output_cap_gets_them(self):
        jid = self.section("managed")
        self.start()
        job = self.w.view(self.w.jobs[jid])
        self.L._launch_aux(jid, "steven", job, self.w.now, "steven:q1", "Answer it.")
        cmd, env = self.launcher.launched[0]
        self.assert_managed(cmd, env, job["project_id"])
        self.assertEqual(list(self.settings(cmd.argv)), ["hooks"])

    def test_the_project_manager_and_scribe_do_not(self):
        jid = self.section("managed")
        job = self.w.view(self.w.jobs[jid])
        for i, role in enumerate(("manager", "scribe")):
            self.start()
            self.L._launch_aux(jid, role, job, self.w.now, "%s:x" % role, "Go.")
            cmd, env = self.launcher.launched[i]
            self.assertEqual((cmd.stdin, self.settings(cmd.argv)), ("Go.", {}))
            self.assertNotIn("OPSCTL_BOARD_ID", env)
        self.assertEqual(self.reads(), [])


class ClassicTest(ManagedCase):
    def test_a_job_without_a_project_is_unchanged_and_reads_no_project(self):
        jid = self.approved()
        self.start()
        self.run_for(5)
        self.assert_classic(jid)
        self.assertEqual(self.reads(), [])

    def test_a_standing_board_job_without_a_project_is_unchanged(self):
        jid = self.approved()
        self.w.jobs[jid]["board_id"] = "board-1"
        self.start()
        self.run_for(5)
        self.assert_classic(jid)
        self.assertEqual(self.reads(), [])

    def test_a_classic_project_and_a_hub_without_mode_are_unchanged(self):
        for mode in ("classic", None):
            with self.subTest(mode=mode):
                self.tearDown()
                self.setUp()
                jid = self.section(mode)
                self.start()
                self.run_for(5)
                self.assert_classic(jid)

    def test_a_failed_project_read_is_logged_and_launches_a_classic_role_without_them(self):
        jid = self.qualifying(project_id=self.project("managed"))  # no role of the table, so its start reads no mode

        def broken(pid):
            raise HubError("503 down")
        self.hub.get_project = self.hub.board = broken
        self.start()
        self.run_for(5)
        self.assert_classic(jid, "qualifier")
        self.assertTrue(any(jid in line and "503 down" in line for line in self.logs), self.logs)


class ReuseTest(ManagedCase):
    def test_a_project_read_in_the_same_poll_is_not_read_again(self):
        jid = self.section("managed")
        self.w.projects[self.w.jobs[jid]["project_id"]]["state"] = "active"
        self.start()
        self.run_for(1)
        self.L._scribe_projects(self.w.now + 10 ** 6)
        n = len(self.reads())
        job = self.w.view(self.w.jobs[jid])
        self.start()
        self.L._launch_aux(jid, "devops", job, self.w.now + 10 ** 6, "devops:x", "Fix.")
        self.assertEqual(len(self.reads()), n)
        self.assertIn(MARK, self.launcher.launched[-1][0].stdin)


del Case, ManagedCase  # base classes: not run on their own
