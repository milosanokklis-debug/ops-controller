"""The Qualifier's tier comes from the pre-check (agents.qualifier_tier) and is kept on resume."""
import unittest

from tests.agentsim import ScriptLauncher
from tests.test_listener import SIDS, Case


def agents_of(launcher):
    return [c.argv[c.argv.index("--agent") + 1] for c, _ in launcher.launched]


def ask(text):
    return lambda a: a.job("ask", "--text", text)


def model_of(cmd):
    return cmd.argv[cmd.argv.index("--model") + 1]


class QualifierTierTest(Case):
    """The Qualifier's tier comes from the pre-check (agents.qualifier_tier), is named on the hub progress line and is
    kept when the session resumes, even if the job changed meanwhile."""

    def start(self, scripts):
        self.launcher = ScriptLauncher(self.hub, scripts)
        self.L = self.make(launcher=self.launcher)

    def started(self, jid):
        return [p["text"] for p in self.w.progress if p["job_id"] == jid and p["text"].startswith("qualifier ")]

    def test_easy_job_on_sonnet_named_in_progress(self):
        jid = self.qualifying()
        self.start([("qualifier", None, 3)])
        self.run_for(20)
        self.assertEqual(model_of(self.launcher.launched[0][0]), "sonnet")
        self.assertEqual(self.started(jid)[0], "qualifier started on this device (session %s, model sonnet)" % SIDS[0])

    def test_hard_job_on_opus_named_in_progress(self):
        jid = self.w.create_job("personal", "me/app", "Auth rework", "Move login to OAuth")
        self.w.submit(jid)
        self.start([("qualifier", None, 3)])
        self.run_for(20)
        self.assertEqual(model_of(self.launcher.launched[0][0]), "opus")
        self.assertIn("model opus)", self.started(jid)[0])

    def test_resumed_qualifier_keeps_its_model(self):
        jid = self.qualifying()
        changed = lambda a: self.w.jobs[jid].update(prompt="Rework the security of the login")
        self.start([("qualifier", ask("Wait for the UI job or go first?"), 3), ("qualifier", None, 3)])
        self.run_for(20)
        changed(None)
        self.w.person_answer(self.w.open_questions(jid)[0]["id"], "Go first.")
        self.run_for(200)
        self.assertEqual(agents_of(self.launcher), ["qualifier", "qualifier"])
        q2 = self.launcher.launched[1][0]
        self.assertIn("--resume", q2.argv)
        self.assertEqual(model_of(q2), "sonnet")
        self.assertIn("qualifier resumed on this device (session %s, model sonnet)" % SIDS[0], self.started(jid))

    def test_builder_line_unchanged(self):
        jid = self.w.create_job("personal", "me/app", "Dark mode", "Add a toggle", agent="ops-builder", tier="sonnet")
        self.w.jobs[jid].update(state="approved", handoff="# H")
        self.start([("ops-builder", None, 3)])
        self.run_for(20)
        lines = [p["text"] for p in self.w.progress if p["job_id"] == jid and p["text"].startswith("builder ")]
        self.assertEqual(lines[0], "builder started on this device (session %s)" % SIDS[0])


if __name__ == "__main__":
    unittest.main()
