"""BigBossSteven answers every frontline agent's question: Devops (on a review or done job, no Builder slot) waits
and is resumed with the answer on the device that asked; ui-builder and local-builder questions still get Steven."""
import json
import os
import unittest

from tests.agentsim import ScriptLauncher
from tests.test_listener import Case


def agents_of(launcher):
    return [c.argv[c.argv.index("--agent") + 1] for c, _ in launcher.launched]


def ask(text):
    return lambda a: a.job("ask", "--text", text)


def steven_answers(a):
    j = json.loads(a.job("show"))
    for q in j["questions"]:
        if q["audience"] == "steven" and q["answer"] is None:
            a.job("answer", "--question", q["id"], "--text", "Pin it: the lockfile already pins the rest.")


class DevopsAsksTest(Case):
    def review_job(self):
        jid = self.approved()
        self.w.jobs[jid].update(state="review", holder=None, lease_expires_at=None)
        self.w._set_flag(jid, "devops", "CI is red on the PR", "hub")
        return jid

    def run_two(self, secs, L2):
        for t in range(int(self.w.now), int(self.w.now) + secs):
            self.w.tick(t)
            self.L.tick(t)
            L2.tick(t)

    def check(self, jid, devops_ask, other_slot=False):
        seen = []
        self.launcher = ScriptLauncher(self.hub, [
            ("devops", devops_ask, 3), ("bigbosssteven", steven_answers, 3),
            ("devops", lambda a: (seen.append(a.cmd), a.job("flag", "clear", "--kind", "devops")), 3)])
        self.L = self.make(launcher=self.launcher)
        other = ScriptLauncher(self.w.device("d2", "personal"), [("devops", None, 3)] * 4)
        L2 = self.make(launcher=other, hub=self.w.device("d2", "personal"),
                       state_dir=os.path.join(self.tmp.name, "state2"))
        if other_slot:  # the Builder's slot is on the other device: its Steven leaves the Devops question alone
            L2.slots[jid] = {"job_id": jid, "role": "builder", "state": "dead", "dead_at": self.w.now, "session_id": None}
            self.w.jobs[jid]["holder"] = "d2"
        self.run_two(600, L2)
        self.assertEqual(agents_of(self.launcher), ["devops", "bigbosssteven", "devops"])
        self.assertNotIn("bigbosssteven", agents_of(other))
        if other_slot:
            self.assertIn(jid, L2.slots)
        resumed = seen[0]
        self.assertEqual(resumed.argv[resumed.argv.index("--resume") + 1],
                         self.launcher.launched[0][0].argv[self.launcher.launched[0][0].argv.index("--session-id") + 1])
        self.assertIn("Pin it: the lockfile already pins the rest.", resumed.stdin)
        key = [k for k in self.L.tries if k.startswith("devops:")]
        self.assertEqual([self.L.tries[k] for k in key], [1])
        self.assertEqual(self.L.asked, {})

    def test_devops_on_a_review_job_asks_steven_and_is_resumed(self):
        jid = self.review_job()
        self.check(jid, ask("Pin the node version or float it?"))
        self.assertEqual(self.w.jobs[jid]["state"], "review")

    def test_devops_on_a_job_that_is_done_meanwhile(self):
        jid = self.review_job()

        def done_then_ask(a):
            self.w.jobs[jid]["state"] = "done"
            a.job("ask", "--text", "Pin the node version or float it?")
        self.check(jid, done_then_ask)
        self.assertEqual(self.w.jobs[jid]["state"], "done")

    def test_the_builder_slot_device_runs_no_steven_for_it(self):
        self.check(self.review_job(), ask("Pin the node version or float it?"), other_slot=True)


class BuilderAsksTest(Case):
    def builder_asks(self, agent):
        jid = self.approved(agent=agent)
        seen = []
        self.launcher = ScriptLauncher(self.hub, [
            (agent, ask("Which date format?"), 3), ("bigbosssteven", steven_answers, 3),
            (agent, lambda a: seen.append(a.cmd), 3)])
        self.L = self.make(launcher=self.launcher)
        self.run_for(300)
        self.assertEqual(agents_of(self.launcher)[:3], [agent, "bigbosssteven", agent])
        self.assertIn("--resume", seen[0].argv)
        self.assertIn("Pin it: the lockfile already pins the rest.", seen[0].stdin)
        return jid

    def test_ui_builder(self):
        self.builder_asks("ui-builder")

    def test_local_builder(self):
        self.builder_asks("local-builder")


if __name__ == "__main__":
    unittest.main()
