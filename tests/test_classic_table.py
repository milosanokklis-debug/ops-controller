"""A classic job whose agent the role table opens ("classic" in its modes) runs from the table; the others, and every
session that already runs, go on from their agent file."""
from unittest import mock

from opsctl import agents
from tests.fakes import FakeHandle
from tests.test_listener import SIDS, Case

NAME = "ops-builder"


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

    def test_a_session_found_from_the_progress_log_goes_on_the_way_it_started(self):
        for before, after, check in (((), ("classic",), self.assert_file), (("classic",), (), self.assert_table)):
            with self.subTest(before=before):
                self.launcher.launched.clear()
                self.switch(*before)
                jid = self.approved()
                self.running()
                self.L.start_stage(jid, "builder", self.w.view(self.w.jobs[jid]), self.w.now)
                sid = self.flag_of(self.argv(), "--session-id")
                self.switch(*after)
                for i in (1, 2):  # the resumed session is found the same way again
                    self.L.slots.clear()
                    self.running()
                    self.L.start_stage(jid, "builder", self.w.view(self.w.jobs[jid]), self.w.now)
                    self.assertEqual(self.flag_of(self.argv(i), "--resume"), sid)
                    check(i)


del Case, ClassicCase  # base classes: not run on their own
