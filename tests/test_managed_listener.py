"""The listener starts and resumes the Builder of an AI-managed project's job from the role table (no --agent); a classic
project's launches stay classic, and a project that cannot be read starts no Builder."""
from opsctl import agents
from opsctl.hub import HubError
from tests.fakes import FakeHandle
from tests.test_classic_table import opened
from tests.test_listener import SIDS, Case


class ManagedListenerCase(Case):
    def setUp(self):
        super().setUp()
        self.logs = []
        self.L = self.make(log=self.logs.append)

    def project(self, mode):
        pid = self.w.create_project("personal", "Big", ["me/app"], doc="d", doc_version=1)
        self.w.projects[pid]["mode"] = mode
        return pid

    def section(self, pid, key="a", **kw):
        return self.approved(project_id=pid, project_role="section", section_key=key, **kw)

    def running(self, n=1):
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, pid=100 + i) for i in range(n)])

    def reads(self):
        return [c for c in self.hub.calls if c[0] == "get_project"]

    def assert_base(self, i=0):
        cmd = self.launcher.launched[i][0]
        self.assertNotIn("--agent", cmd.argv)
        self.assertNotIn("kit-code:", cmd.stdin)

    def assert_classic(self, jid, i=0):
        """Launch i ran from the ops-builder entry."""
        self.assert_base(i)
        slot = self.L.slots[jid]
        self.assertEqual((slot.get("table"), slot.get("managed")), (True, None))

    def break_reads(self):
        read = self.hub.get_project

        def broken(pid):
            raise HubError("503 down")
        self.hub.get_project = broken
        self.addCleanup(setattr, self.hub, "get_project", read)
        return lambda: setattr(self.hub, "get_project", read)


class StartTest(ManagedListenerCase):
    def test_a_managed_job_starts_as_base_claude_and_keeps_its_agent_name_in_the_slot(self):
        jid = self.section(self.project("managed"))
        self.running()
        self.run_for(5)
        self.assert_base()
        self.assertIn(agents.TABLE["builder"]["task"], self.launcher.launched[0][0].stdin)
        self.assertEqual(self.L.slots[jid]["agent"], "ops-builder")

    @opened("classic")
    def test_a_classic_project_and_a_job_without_one_start_the_classic_entry(self):
        for pid, reads in ((self.project("classic"), True), (None, False)):
            with self.subTest(project=pid):
                self.tearDown()
                self.setUp()
                jid = self.approved(project_id=self.project("classic")) if pid else self.approved()
                self.running()
                self.run_for(5)
                self.assert_classic(jid)
                self.assertNotIn("WebSearch", self.flag_of(self.argv(), "--settings"))
                self.assertIn(agents.TABLE["ops-builder"]["task"], self.launcher.launched[0][0].stdin)
                self.assertEqual(bool(self.reads()), reads)

    def test_a_qualifier_of_a_classic_project_stays_classic(self):
        self.qualifying(project_id=self.project("classic"), project_role="section", section_key="a")
        self.running()
        self.run_for(5)
        self.assertEqual(self.flag_of(self.argv(), "--agent"), "project-qualifier")

    def test_a_failed_project_read_starts_nothing_and_the_next_pass_the_right_one(self):
        jid = self.section(self.project("managed"))
        mend = self.break_reads()
        self.running()
        self.run_for(5)
        self.assertEqual(self.launcher.launched, [])
        self.assertTrue(any(jid in line and "503 down" in line for line in self.logs), self.logs)
        mend()
        self.run_for(60)
        self.assertEqual(len(self.launcher.launched), 1)
        self.assert_base()
        self.assertEqual(self.w.jobs[jid]["attempts"], 0)

    def test_a_local_builder_whose_project_cannot_be_read_is_offered_again(self):
        jid = self.section(self.project("managed"), agent="local-builder")
        mend = self.break_reads()
        self.running()
        self.run_for(5)
        self.assertEqual(self.launcher.launched, [])
        self.assertNotIn(jid, self.L.slots, "a held local-builder would take a PR job's build slot")
        mend()
        self.run_for(700)
        self.assert_base()
        self.assertIn("opsctl job finish", self.launcher.launched[0][0].stdin)

    def test_two_launches_in_one_project_read_it_once(self):
        pid = self.project("managed")
        jobs = [self.w.view(self.w.jobs[self.section(pid, key)]) for key in "ab"]
        self.running(2)
        for j in jobs:
            self.L.start_stage(j["id"], "builder", j, self.w.now)
        self.assertEqual(len(self.launcher.launched), 2)
        self.assertEqual(len(self.reads()), 1)


class ResumeTest(ManagedListenerCase):
    def resume(self, mode, during=lambda: None):
        """Launch a Builder that ends early; `during` runs before the listener resumes its session."""
        jid = self.section(self.project(mode))
        self.launcher.add(FakeHandle(ticks=3, rc=0, pid=1))
        self.running()
        self.run_for(2)
        self.assertEqual(len(self.launcher.launched), 1)
        during()
        self.run_for(300)
        self.assertEqual(self.flag_of(self.argv(1), "--resume"), SIDS[0])
        return jid

    def test_a_managed_builder_resumes_without_an_agent(self):
        self.resume("managed")
        self.assert_base(1)

    def test_it_resumes_the_way_it_started_when_the_project_cannot_be_read(self):
        self.resume("managed", during=self.break_reads)
        self.assert_base(1)
        self.assertIn("WebSearch", self.flag_of(self.argv(1), "--settings"))

    @opened("classic")
    def test_it_resumes_the_way_it_started_when_the_mode_changed(self):
        def flip():
            for p in self.w.projects.values():
                p["mode"] = "managed"
        jid = self.resume("classic", during=flip)
        self.assert_classic(jid, 1)

    def test_a_lost_session_starts_fresh_as_base_claude(self):
        self.L = self.make(log=self.logs.append, session_exists=lambda cwd, sid: False)
        self.section(self.project("managed"))
        self.launcher.add(FakeHandle(ticks=3, rc=0, pid=1))
        self.running()
        self.run_for(300)
        self.assertIn("--session-id", self.argv(1))
        self.assert_base(1)

    def test_a_session_found_from_the_progress_log_resumes_as_base_claude(self):
        jid = self.section(self.project("managed"))
        self.running(2)
        self.run_for(5)
        self.L.slots.clear()
        self.L.start_stage(jid, "builder", self.w.view(self.w.jobs[jid]), self.w.now)
        self.assertEqual(self.flag_of(self.argv(1), "--resume"), SIDS[0])
        self.assert_base(1)


del Case, ManagedListenerCase  # base classes: not run on their own
