"""Only the owner answers a Qualifier's questions: no BigBossSteven on a needs_answers job, on any device, and an old
state.json with the removed Qualifier-Steven record still loads."""
import json
import os
import unittest

from opsctl import state
from tests.agentsim import ScriptLauncher
from tests.test_listener import Case


def agents_of(launcher):
    return [c.argv[c.argv.index("--agent") + 1] for c, _ in launcher.launched]


def ask(text):
    return lambda a: a.job("ask", "--text", text)


class NoQualifierStevenTest(Case):
    def setUp(self):
        super().setUp()
        self.jid = self.qualifying()
        self.launcher = ScriptLauncher(self.hub, [("qualifier", ask("Wait for the UI job or go first?"), 3)])
        self.L = self.make(launcher=self.launcher)

    def still_open(self):
        self.assertEqual(self.w.jobs[self.jid]["state"], "needs_answers")
        self.assertIsNone(self.w.open_questions(self.jid)[0]["answer"])

    def test_one_device_launches_only_the_qualifier(self):
        self.run_for(600)
        self.assertEqual(agents_of(self.launcher), ["qualifier"])
        self.still_open()

    def test_a_second_lane_device_launches_nothing(self):
        other = ScriptLauncher(self.w.device("d2", "personal"), [])
        L2 = self.make(launcher=other, hub=self.w.device("d2", "personal"),
                       state_dir=os.path.join(self.tmp.name, "state2"))
        for t in range(int(self.w.now), int(self.w.now) + 600):
            self.w.tick(t)
            self.L.tick(t)
            L2.tick(t)
        self.assertEqual(agents_of(other), [])
        self.assertEqual(agents_of(self.launcher), ["qualifier"])
        self.still_open()

    def test_a_restarted_listener_launches_nothing(self):
        self.run_for(20)
        L2 = self.make(launcher=self.launcher)
        self.run_for(600, L=L2)
        self.assertEqual(agents_of(self.launcher), ["qualifier"])
        self.still_open()


class OldStateTest(Case):
    def test_old_record_loads_and_the_next_save_drops_it(self):
        state.update(self.sd, listener={"slots": {}, "aux": {}, "qsteven": {"j1": {"questions": ["q1"], "at": 1}},
                                        "tries": {"qsteven:q1": 1, "steven:q2": 1}})
        self.run_for(70)
        self.assertFalse(hasattr(self.L, "qsteven"))
        with open(os.path.join(self.sd, "state.json")) as f:
            saved = json.load(f)["listener"]
        self.assertNotIn("qsteven", saved)
        self.assertEqual(saved["tries"], {"steven:q2": 1})


if __name__ == "__main__":
    unittest.main()
