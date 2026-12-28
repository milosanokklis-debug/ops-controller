"""BigBossSteven answers the Qualifier's questions first (hub contract v3.17): the device whose Qualifier asked
starts one Steven per job, each question at most once; rules.py matches and unanswered questions stay open for the
owner (no HELPMEE, no ask, no relaunch)."""
import json
import os
import unittest

from tests.agentsim import ScriptLauncher
from tests.fakes import agent_of
from tests.test_classic_table import opened
from tests.test_listener import SIDS, Case
from tests.test_steven import MENTION


def agents_of(launcher):
    return [agent_of(c) for c, _ in launcher.launched]


def ask(text):
    return lambda a: a.job("ask", "--text", text)


def steven_answers(a):
    j = json.loads(a.job("show"))
    a.job("board")
    for q in j["questions"]:
        if q["audience"] == "owner" and q["answer"] is None and q["id"] in a.cmd.stdin:
            a.job("answer", "--question", q["id"], "--text", "Go first: the data path does not depend on the UI job.")


class QualifierStevenTest(Case):
    def setUp(self):
        super().setUp()
        self.jid = self.qualifying()

    def start(self, scripts, **kw):
        self.launcher = ScriptLauncher(self.hub, scripts)
        self.L = self.make(launcher=self.launcher, **kw)
        return self.L

    def owner_q(self):
        return [q for q in self.w.questions if q["job_id"] == self.jid and q["audience"] == "owner"]

    def no_escalation(self):
        asks = [c for c in self.hub.calls if c[0] == "ask"]
        self.assertEqual(len(asks), 1, asks)  # only the Qualifier's own question
        self.assertIsNone(self.w.active_flag(self.jid, "helpmee"))
        self.assertEqual(len(self.owner_q()), 1)

    def test_a_steven_answers_and_the_qualifier_resumes_with_it(self):
        seen = []
        self.start([("qualifier", ask("Wait for the UI job or go first?"), 3),
                    ("bigbosssteven", steven_answers, 3),
                    ("qualifier", lambda a: seen.append(a.cmd.stdin), 3)])
        self.run_for(200)
        self.assertEqual(agents_of(self.launcher), ["qualifier", "bigbosssteven", "qualifier"])
        st = self.launcher.launched[1]
        self.assertEqual(st[1]["OPSCTL_ROLE"], "steven")
        self.assertIn("Wait for the UI job or go first?", st[0].stdin)
        q = self.owner_q()[0]
        self.assertEqual(q["answered_by"], "device:d1")
        self.assertTrue(any("(BigBossSteven, v3.17)" in p["text"] for p in self.w.progress))
        self.assertIn("Answer from device:d1 (BigBossSteven) (instructions):\nGo first", seen[0])
        self.assertEqual(self.launcher.scripts, [])
        self.assertNotIn(self.jid, self.L.qsteven)  # dropped once the job left needs_answers

    def test_b_rules_match_is_left_for_the_owner_without_a_model(self):
        self.start([("qualifier", ask("Should we buy the $20/month pro plan?"), 3)])
        self.run_for(300)
        self.assertEqual(agents_of(self.launcher), ["qualifier"])
        self.assertEqual(self.w.jobs[self.jid]["state"], "needs_answers")
        self.assertIsNone(self.owner_q()[0]["answer"])
        self.no_escalation()

    def left_for_the_owner(self, text):
        def asked(a):
            a.job("ask", "--text", "Which look?")
            self.w.questions[-1]["text"] = text
        self.start([("qualifier", asked, 3)])
        self.run_for(300)
        self.assertEqual(agents_of(self.launcher), ["qualifier"])
        self.assertIsNone(self.owner_q()[0]["answer"])
        self.no_escalation()

    def test_b_an_art_direction_question_is_left_for_the_owner_without_a_model(self):
        self.left_for_the_owner("ART DIRECTION (round 1): Which look?\nA: calm\nB: loud")

    def test_b_a_failed_art_direction_is_left_for_the_owner_without_a_model(self):
        self.left_for_the_owner('HELPMEE (art direction images): Chromium did not start. Answer "done" when it is fixed.')

    def test_b_an_art_direction_question_does_not_hold_back_the_others(self):
        def two(a):
            a.job("ask", "--text", "Wait for the UI job?")
            self.w.questions.append(dict(self.w.questions[-1], id="art", text="ART DIRECTION (round 1): Which look?"))

        def answers_the_plain_one(a):
            a.job("answer", "--question", self.owner_q()[0]["id"], "--text", "Go first.")
        self.start([("qualifier", two, 3), ("bigbosssteven", answers_the_plain_one, 3)])
        self.run_for(100)
        self.assertEqual(agents_of(self.launcher), ["qualifier", "bigbosssteven"])
        plain, art = self.owner_q()
        self.assertEqual(plain["answered_by"], "device:d1")
        self.assertIsNone(art["answer"])
        self.assertIn("- art: left for the owner: ", self.launcher.launched[1][0].stdin)

    def test_b_a_mention_only_question_reaches_steven(self):
        self.start([("qualifier", ask(MENTION), 3), ("bigbosssteven", None, 3)])
        self.run_for(300)
        self.assertEqual(agents_of(self.launcher), ["qualifier", "bigbosssteven"])
        prompt = self.launcher.launched[1][0].stdin
        self.assertIn(MENTION, prompt)
        self.assertNotIn("Questions left for the owner by the listener", prompt)
        self.no_escalation()

    def test_c_steven_ends_without_answering_and_is_not_restarted(self):
        self.start([("qualifier", ask("Which colour should the toggle be?"), 3), ("bigbosssteven", None, 3)])
        self.run_for(600)
        self.assertEqual(agents_of(self.launcher), ["qualifier", "bigbosssteven"])
        self.assertIsNone(self.owner_q()[0]["answer"])
        self.assertEqual(self.w.jobs[self.jid]["state"], "needs_answers")
        self.no_escalation()
        # a restarted listener does not relaunch it either
        L2 = self.make(launcher=self.launcher)
        self.run_for(300, L=L2)
        self.assertEqual(agents_of(self.launcher), ["qualifier", "bigbosssteven"])

    def test_d_another_lane_device_never_starts_steven(self):
        self.start([("qualifier", ask("Wait for the UI job?"), 3), ("bigbosssteven", None, 3)])
        other = ScriptLauncher(self.w.device("d2", "personal"), [])
        L2 = self.make(launcher=other, hub=self.w.device("d2", "personal"),
                       state_dir=os.path.join(self.tmp.name, "state2"))
        for t in range(int(self.w.now), int(self.w.now) + 300):
            self.w.tick(t)
            self.L.tick(t)
            L2.tick(t)
        self.assertEqual(agents_of(other), [])
        self.assertEqual(agents_of(self.launcher), ["qualifier", "bigbosssteven"])

    def test_e_owner_first_makes_steven_quiet(self):
        def owner_then_steven(a):
            q = self.owner_q()[0]
            self.w.person_answer(q["id"], "Owner: wait for it.")
            a.job("answer", "--question", q["id"], "--text", "Go first.")  # exit 0, nothing written
        self.start([("qualifier", ask("Wait for the UI job?"), 3), ("bigbosssteven", owner_then_steven, 3),
                    ("qualifier", None, 3)])
        self.run_for(200)
        q = self.owner_q()[0]
        self.assertEqual((q["answer"], q["answered_by"]), ("Owner: wait for it.", "person:owner"))
        self.assertFalse(any("v3.17" in p["text"] for p in self.w.progress))

    def test_old_hub_403_one_launch_question_stays_open(self):
        self.w.qualifier_answers = False
        out = []

        def steven_tries(a):
            import io
            from opsctl import jobcli
            o = io.StringIO()
            out.append(jobcli.main(["answer", "--question", self.owner_q()[0]["id"], "--text", "x"], env=a.env,
                                   hub=a.hub, out=o))
            out.append(o.getvalue())
        self.start([("qualifier", ask("Wait for the UI job?"), 3), ("bigbosssteven", steven_tries, 3)])
        self.run_for(600)
        self.assertEqual(agents_of(self.launcher), ["qualifier", "bigbosssteven"])
        self.assertEqual(out[0], 1)
        self.assertIn("leave it for the owner", out[1])
        self.assertIsNone(self.owner_q()[0]["answer"])
        self.no_escalation()

    def test_the_record_survives_a_listener_restart(self):
        self.start([("qualifier", ask("Wait for the UI job?"), 3)])
        self.run_for(20)  # the Qualifier asked and ended; the next poll (30 s) has not come yet
        self.assertEqual(self.w.jobs[self.jid]["state"], "needs_answers")
        self.assertIn(self.jid, self.L.qsteven)
        self.launcher.launched.clear()
        self.launcher.scripts = [("bigbosssteven", None, 3)]
        L2 = self.make(launcher=self.launcher)  # a fresh listener: what it knows comes from state.json
        self.run_for(300, L=L2)
        self.assertEqual(agents_of(self.launcher), ["bigbosssteven"])

    def test_a_beat_before_the_qualifier_exits_still_records_it(self):
        from tests.fakes import FakeHandle, FakeLauncher
        launcher = FakeLauncher()
        launcher.add(FakeHandle(ticks=200, rc=0, pid=701), FakeHandle(ticks=10 ** 6, pid=702))
        self.L = self.make(launcher=launcher)
        self.run_for(10)
        self.hub.ask(self.jid, "Wait for the UI job?")  # the lease is released; the Qualifier still runs
        self.run_for(150)  # a beat renews, gets lease_lost and drops the slot before the Qualifier exits
        self.assertNotIn(self.jid, self.L.slots)
        self.assertEqual(agents_of(launcher), ["qualifier", "bigbosssteven"])

    def test_board_lists_jobs_in_flight_first(self):
        import io
        from opsctl import jobcli
        old = self.w.create_job("personal", "me/old", "Old done job", "x")
        self.w.jobs[old]["state"] = "done"
        order = list(self.w.jobs)
        self.w.jobs = {k: self.w.jobs[k] for k in [old] + [k for k in order if k != old]}
        o = io.StringIO()
        rc = jobcli.main(["board"], env={"OPSCTL_JOB_ID": self.jid, "OPSCTL_ROLE": "steven"}, hub=self.hub, out=o)
        self.assertEqual(rc, 0)
        self.assertLess(o.getvalue().index(self.jid), o.getvalue().index(old))

    def test_steven_runs_in_the_qualify_scratch_dir_role(self):
        self.start([("qualifier", ask("Wait for the UI job?"), 3), ("bigbosssteven", None, 3)])
        self.run_for(100)
        self.assertIn((self.jid, "steven"), self.prepared)


if __name__ == "__main__":
    unittest.main()


def model_of(cmd):
    return cmd.argv[cmd.argv.index("--model") + 1]


class QualifierTierTest(Case):
    """The Qualifier's tier comes from the pre-check (agents.qualifier_tier), is named on the hub progress line and is
    kept when a later stage starts a fresh session, even if the job changed meanwhile."""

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

    def test_relaunched_qualifier_keeps_its_model_in_a_fresh_session(self):
        jid = self.qualifying()
        changed = lambda a: self.w.jobs[jid].update(prompt="Rework the security of the login")
        self.start([("qualifier", ask("Wait for the UI job or go first?"), 3),
                    ("bigbosssteven", lambda a: (changed(a), steven_answers(a)), 3),
                    ("qualifier", None, 3)])
        self.run_for(200)
        self.assertEqual(agents_of(self.launcher), ["qualifier", "bigbosssteven", "qualifier"])
        q2 = self.launcher.launched[2][0]
        self.assertNotIn("--resume", q2.argv)
        self.assertEqual(model_of(q2), "sonnet")
        self.assertIn("qualifier started on this device (session %s, model sonnet)" % SIDS[2], self.started(jid))

    @opened("classic")
    def test_builder_line_names_no_model(self):
        jid = self.w.create_job("personal", "me/app", "Dark mode", "Add a toggle", agent="ops-builder", tier="sonnet")
        self.w.jobs[jid].update(state="approved", handoff="# H")
        self.start([("ops-builder", None, 3)])
        self.run_for(20)
        lines = [p["text"] for p in self.w.progress if p["job_id"] == jid and p["text"].startswith("builder ")]
        self.assertEqual(lines[0], "builder started on this device (session %s, role table)" % SIDS[0])
