"""Step 6, AC-6.6: a personal-lane job walks qualify -> owner answers -> approve -> build -> Steven -> PR -> done
with only per-event agents, scripted through `opsctl job`, and no owner step after approval."""
import os
import tempfile
import unittest

from tests.agentsim import HEAD, ScriptLauncher
from tests.test_listener import SIDS, Case

GOOD_HANDOFF = open(os.path.join(os.path.dirname(__file__), "fixtures", "handoff_local.md")).read()

PR = "https://github.com/me/app/pull/9"


class WalkTest(Case):
    def test_AC_6_6_full_walk(self):
        w = self.w
        jid = w.create_job("personal", "me/app", "Dark mode", "Add a dark mode toggle")
        w.submit(jid)
        hfile = os.path.join(self.tmp.name, "handoff.md")
        with open(hfile, "w") as f:
            f.write(GOOD_HANDOFF)

        def qualifier_asks(a):
            a.job("ask", "--text", "Which page gets the toggle?")

        def steven_leaves_it(a):  # a taste question: Steven leaves it open for the owner (v3.17)
            assert "Which page gets the toggle?" in a.cmd.stdin, a.cmd.stdin
            a.job("board")

        def qualifier_qualifies(a):
            assert "settings page" in a.cmd.stdin, a.cmd.stdin
            a.job("qualify", "--handoff-file", hfile, "--brief", "Add a dark mode toggle on settings.",
                  "--tier", "sonnet", "--agent", "ops-builder", "--mode", "light", "--reasoning", "one module, small change",
                  "--estimate", "S", "--estimate-reason", "like the last settings toggle")

        def builder_asks(a):
            a.job("progress", "--text", "issue opened", "--issue-url", "https://github.com/me/app/issues/3",
                  "--step", "1", "--of", "2")
            a.job("ask", "--text", "Store the choice in localStorage or a cookie?")

        def steven_answers(a):
            import json
            j = json.loads(a.job("show"))
            q = [q for q in j["questions"] if q["audience"] == "steven" and q["answer"] is None][0]
            a.job("answer", "--question", q["id"], "--text", "localStorage. Why: no server round trip.")
            a.job("progress", "--text", "Steven: storage -> localStorage")

        def builder_finishes(a):
            assert "localStorage" in a.cmd.stdin, a.cmd.stdin
            a.job("progress", "--text", "toggle built, tests green", "--step", "2", "--of", "2")
            a.job("review", "--pr", PR)
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
                f.write("ran\n")
            self.addCleanup(os.unlink, f.name)
            out = f.name
            for step, kind, rc in (("1", "test-red", "1"), ("1", "test-green", "0"), ("2", "test-red", "1"),
                                   ("2", "test-green", "0"), ("done:1", "command", "0"), ("done:2", "command", "0"),
                                   ("simplicity", "simplicity", "0")):
                a.job("proof", "add", "--step", step, "--kind", kind, "--exit-code", rc, "--sha", HEAD,
                      "--repo", "me/app", "--command", "npm test", "--excerpt-file", out)
            a.job("done", "--pr", PR)

        self.launcher = ScriptLauncher(self.hub, [
            ("qualifier", qualifier_asks, 3),
            ("bigbosssteven", steven_leaves_it, 3),
            ("qualifier", qualifier_qualifies, 3),
            ("ops-builder", builder_asks, 3),
            ("bigbosssteven", steven_answers, 3),
            ("ops-builder", builder_finishes, 3),
        ])
        L = self.make(launcher=self.launcher)
        self.run_for(60, L=L)
        self.assertEqual(w.jobs[jid]["state"], "needs_answers")
        owner_q = w.open_questions(jid, "owner")[0]
        w.person_answer(owner_q["id"], "The settings page.")  # owner step 1
        self.run_for(90, L=L)
        self.assertEqual(w.jobs[jid]["state"], "awaiting_approval")
        self.assertEqual(w.jobs[jid]["tier"], "sonnet")
        w.approve(jid)  # owner step 2: the last one
        events_before = len(w.events)
        self.run_for(600, L=L)
        j = w.jobs[jid]
        self.assertEqual(j["state"], "done")
        self.assertEqual(j["pr_url"], PR)
        self.assertEqual(self.launcher.scripts, [])
        argvs = [c.argv for c, _ in self.launcher.launched]
        self.assertNotIn("--resume", argvs[2])  # the answered qualifier starts a fresh session
        self.assertNotEqual(argvs[2][argvs[2].index("--session-id") + 1], SIDS[0])
        self.assertIn("--resume", argvs[5])  # the builder resumed with Steven's answer
        self.assertEqual(argvs[5][argvs[5].index("--resume") + 1], argvs[3][argvs[3].index("--session-id") + 1])
        later = [e for e in w.events[events_before:] if e["actor"].startswith("person")]
        self.assertEqual(later, [])
        steven_q = [q for q in w.questions if q["audience"] == "steven"][0]
        self.assertEqual(steven_q["answered_by"], "device:d1")
        self.assertEqual(L.slots, {})


if __name__ == "__main__":
    unittest.main()
