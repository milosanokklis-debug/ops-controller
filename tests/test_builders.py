"""Three Builder definitions (ops-builder, ui-builder, local-builder) under the one "builder" role: the listener starts
the one job.agent names, and max_builds, the repo lock, leases and the dead-slot path are the same for all three."""
import os
import unittest

from tests.agentsim import ScriptLauncher
from tests.fakes import FakeHandle
from tests.test_listener import Case

LONG = 10 ** 6
PR = "https://github.com/me/app/pull/9"


def running_builders(L):
    return sorted(j for j, s in L.slots.items() if s.get("role") == "builder" and s.get("state") == "running")


class BuildersCase(Case):
    def setUp(self):
        super().setUp()
        self.gh_calls = []

    def gh(self, repo, argv):
        self.gh_calls.append((repo, argv))
        return 0, "[]"

    def agent_of(self, i=0):
        return self.flag_of(self.launcher.launched[i][0].argv, "--agent")


class LocalJobTest(BuildersCase):
    def test_local_job_finishes_with_a_report(self):
        jid = self.approved(agent="local-builder")
        report = os.path.join(self.tmp.name, "report.md")
        with open(report, "w") as f:
            f.write("# Report\nSet up the printer.\n")

        def finishes(a):
            assert "opsctl job finish" in a.cmd.stdin, a.cmd.stdin
            a.job("progress", "--text", "printer set up", "--step", "1", "--of", "1")
            a.job("finish", "--report-file", report)

        self.launcher = ScriptLauncher(self.hub, [("local-builder", finishes, 3)])
        L = self.make(launcher=self.launcher, gh=self.gh)
        self.run_for(120, L=L)
        j = self.w.jobs[jid]
        self.assertEqual((j["state"], j["pr_url"]), ("done", None))
        self.assertIn("Set up the printer", j["note"])
        self.assertEqual(L.slots, {})
        self.assertEqual(self.gh_calls, [])  # no CI read, no PR lookup
        from opsctl.updater import merge_queue
        self.assertEqual(merge_queue(self.sd), [])
        self.assertEqual(L.merge_seen, set())

    def test_local_job_asks_steven_and_resumes(self):
        jid = self.approved(agent="local-builder")
        report = os.path.join(self.tmp.name, "report.md")
        with open(report, "w") as f:
            f.write("# Report\nKept the old folder.\n")

        def asks(a):
            a.job("ask", "--text", "Move the old photos folder or keep it?")

        def answers(a):
            import json
            assert "Agent: local-builder" in a.cmd.stdin, a.cmd.stdin
            q = [q for q in json.loads(a.job("show"))["questions"] if q["answer"] is None][0]
            a.job("answer", "--question", q["id"], "--text", "Keep it. Why: smallest change.")

        def finishes(a):
            assert "Keep it" in a.cmd.stdin, a.cmd.stdin
            a.job("finish", "--report-file", report)

        self.launcher = ScriptLauncher(self.hub, [("local-builder", asks, 3), ("bigbosssteven", answers, 3),
                                                  ("local-builder", finishes, 3)])
        L = self.make(launcher=self.launcher, gh=self.gh)
        self.run_for(600, L=L)
        self.assertEqual(self.w.jobs[jid]["state"], "done")
        argvs = [c.argv for c, _ in self.launcher.launched]
        self.assertEqual(argvs[2][argvs[2].index("--resume") + 1], argvs[0][argvs[0].index("--session-id") + 1])
        self.assertEqual(self.launcher.launched[0][0].cwd, self.launcher.launched[2][0].cwd)

    def test_done_text_says_no_pr_merged_for_a_local_job(self):
        logs = []
        L = self.make(log=logs.append)
        for jid, job, want in (("j-local", {"id": "j-local", "repo": "me/app"}, "job j-local: job done; slot dropped"),
                               ("j-pr", {"id": "j-pr", "repo": "me/app", "pr_url": PR},
                                "job j-pr: PR merged, job done; slot dropped")):
            L.slots[jid] = {"role": "builder", "state": "running"}
            L._merged(jid, job, self.w.now)
            self.assertIn(want, logs)

    def test_local_job_exiting_without_finish_is_a_dead_slot(self):
        jid = self.approved(agent="local-builder")
        self.launcher = ScriptLauncher(self.hub, [("local-builder", None, 3)] * 3)  # 1 start + 2 auto-resumes
        L = self.make(launcher=self.launcher, gh=self.gh)
        self.run_for(60, L=L)
        self.assertEqual(L.slots[jid]["state"], "dead")
        self.assertEqual([self.agent_of(i) for i in range(len(self.launcher.launched))].count("local-builder"), 3)
        self.assertEqual(self.w.jobs[jid]["state"], "building")


class SameRulesTest(BuildersCase):
    def test_max_builds_counts_every_agent(self):
        self.L = self.make(max_builds=2)
        a = self.approved(repo="me/a", agent="local-builder")
        b = self.approved(repo="me/b", agent="ui-builder")
        self.launcher.add(*[FakeHandle(ticks=LONG, pid=101 + i) for i in range(3)])
        self.run_for(35)
        c = self.approved(repo="me/c", agent="ops-builder")
        self.run_for(200)
        self.assertEqual(running_builders(self.L), sorted([a, b]))
        self.assertEqual(self.w.jobs[c]["state"], "approved")
        self.assertEqual(sorted(self.agent_of(i) for i in range(2)), ["local-builder", "ui-builder"])

    def test_AC_2_2_per_repo_cap_counts_every_builder_agent(self):
        self.L = self.make(max_builds=4, max_builds_per_repo=2)
        a = self.approved(repo="me/app", agent="local-builder")
        self.launcher.add(*[FakeHandle(ticks=LONG, pid=101 + i) for i in range(3)])
        self.run_for(35)
        b = self.approved(repo="me/app", path="web", agent="ui-builder")
        c = self.approved(repo="me/app", path="api")  # the hub hands it out; the listener holds it
        self.run_for(200)
        self.assertEqual(running_builders(self.L), sorted([a, b]))
        self.assertEqual(self.L.slots[c]["state"], "queued")
        self.assertEqual(len(self.launcher.launched), 2)

    def test_ui_job_reviews_and_is_done(self):
        jid = self.approved(agent="ui-builder")

        def ships(a):
            assert "You are the ui-builder" in a.cmd.stdin, a.cmd.stdin
            a.job("review", "--pr", PR)
            a.job("done", "--pr", PR)

        self.launcher = ScriptLauncher(self.hub, [("ui-builder", ships, 3)])
        L = self.make(launcher=self.launcher)
        self.run_for(120, L=L)
        self.assertEqual((self.w.jobs[jid]["state"], self.w.jobs[jid]["pr_url"]), ("done", PR))
        self.assertEqual(L.slots, {})

    def refused_job(self, **kw):
        jid = self.approved(**kw)
        self.w.jobs[jid].update(kw)  # approved() fills a default agent and tier; put the broken value back
        self.launcher.add(FakeHandle(ticks=LONG, pid=101))
        self.run_for(35)
        return jid

    def assert_refused(self, jid, word):
        self.assertEqual(self.launcher.launched, [])
        self.assertNotIn(jid, self.L.slots)
        notes = [p["text"] for p in self.w.progress if p["job_id"] == jid]
        self.assertEqual(len([t for t in notes if word in t]), 1, notes)
        other = "tier" if word == "agent" else "agent"
        self.assertNotIn("no valid %s " % other, " ".join(notes))  # names only the broken field  # said once, not on every claim
        f = self.w.active_flag(jid, "devops")
        self.assertIsNotNone(f)
        self.assertIn(word, f["reason"])

    def test_AC_2_1_no_agent_is_not_started_with_a_default(self):
        for i, a in enumerate((None, "", "builder")):
            self.setUp() if i else None
            jid = self.refused_job(agent=a)
            self.assert_refused(jid, "agent")

    def test_AC_2_2_no_tier_is_not_started_with_a_default(self):
        for t in (None, "", "haiku"):
            self.setUp()
            jid = self.refused_job(tier=t)
            self.assert_refused(jid, "tier")

    def test_AC_2_1_a_second_claim_does_not_repeat_the_note(self):
        jid = self.refused_job(agent=None)
        job = self.w.view(self.w.jobs[jid])
        self.L.start_stage(jid, "builder", job, self.w.now)  # the lease lapsed and the hub handed it out again
        self.assert_refused(jid, "agent")

    def test_AC_2_1_flag_is_set_before_the_note(self):
        jid = self.approved()
        self.w.jobs[jid]["agent"] = None
        calls = []
        self.hub.set_flag = lambda *a, **k: calls.append("flag")
        self.hub.progress = lambda *a, **k: calls.append("note")
        self.L.start_stage(jid, "builder", self.w.view(self.w.jobs[jid]), self.w.now)
        self.assertEqual(calls, ["flag", "note"])

    def test_AC_2_1_an_older_devops_flag_does_not_hide_the_gap(self):
        jid = self.approved()
        self.w.jobs[jid]["agent"] = None
        self.w._set_flag(jid, "devops", "CI failing", "device:d1")
        self.hub.claim_stage("approved")  # progress needs the lease
        self.L.start_stage(jid, "builder", self.w.view(self.w.jobs[jid]), self.w.now)
        notes = [p["text"] for p in self.w.progress if p["job_id"] == jid]
        self.assertTrue(any("Builder not started" in t for t in notes), notes)

    def test_a_running_legacy_job_can_still_be_relaunched(self):
        jid = self.approved()
        self.w.jobs[jid].update(state="building", agent=None, tier=None)
        job = self.w.view(self.w.jobs[jid])
        self.launcher.add(FakeHandle(ticks=LONG, pid=101))
        self.assertIsNotNone(self.L.launch(jid, "builder", job, self.w.now))  # the gate is at the stage start only

    def test_AC_2_1_a_gapped_job_on_a_full_repo_is_refused_not_queued(self):
        self.L = self.make(max_builds=4, max_builds_per_repo=1)
        self.approved(repo="me/app")
        self.launcher.add(*[FakeHandle(ticks=LONG, pid=101 + i) for i in range(2)])
        self.run_for(35)
        c = self.approved(repo="me/app", path="api")
        self.w.jobs[c]["agent"] = None
        self.run_for(200)
        self.assertNotIn(c, self.L.slots)
        self.assertIsNotNone(self.w.active_flag(c, "devops"))
        self.assertEqual(len(self.launcher.launched), 1)

    def test_AC_2_1_the_note_is_not_repeated_when_the_claim_view_has_no_flags(self):
        jid = self.approved()
        self.w.jobs[jid]["agent"] = None
        self.hub.claim_stage("approved")
        job = dict(self.w.view(self.w.jobs[jid]), flags=[])
        for _ in range(3):
            self.L.start_stage(jid, "builder", job, self.w.now)
        self.assert_refused(jid, "agent")

    def test_AC_2_3_agent_and_tier_start_as_before(self):
        self.approved(agent="ui-builder", tier="opus")
        self.launcher.add(FakeHandle(ticks=LONG, pid=101))
        self.run_for(35)
        argv = self.launcher.launched[0][0].argv
        self.assertEqual((self.agent_of(), self.flag_of(argv, "--model")), ("ui-builder", "opus"))


class UnknownAgentTest(BuildersCase):
    def test_unknown_agent_fails_with_a_note(self):
        jid = self.approved(agent="evil")
        self.run_for(120)  # a raise would end the test here
        self.assertEqual(self.launcher.launched, [])
        self.assertNotIn(jid, self.L.slots)
        self.assertIsNotNone(self.w.active_flag(jid, "devops"))  # refused up front, Devops gets it
        self.assertIn(("jobs",), [c[:1] for c in self.hub.calls[-3:]])  # still polling

    def test_unknown_agent_on_resume_and_relaunch(self):
        sid = "22222222-2222-4222-8222-000000000001"
        jid = self.approved(agent="evil", session_ref=sid)
        self.w.progress.append({"id": "p0", "job_id": jid, "at": self.w.now, "actor": "device:d1", "step": None,
                                "text": "builder started on this device (session %s)" % sid, "of": None})
        self.run_for(60)
        self.assertEqual(self.launcher.launched, [])
        self.assertIsNotNone(self.w.active_flag(jid, "devops"))
        job = dict(self.w.view(self.w.jobs[jid]), state="building")
        self.L._relaunch(jid, {"role": "builder", "session_id": sid, "cwd": "/w"}, job, self.w.now)
        self.L._relaunch(jid, {"role": "builder", "session_id": None, "cwd": "/w"}, job, self.w.now)
        self.assertEqual(self.launcher.launched, [])


class CiWaitTextTest(unittest.TestCase):
    def test_builder_waits_for_ci_headless(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "agents", "builder.md")) as f:
            text = f.read()
        self.assertIn("gh pr checks <url> --watch --fail-fast --interval 30", text)
        self.assertIn("--log-failed", text)
        self.assertNotIn("gh run watch", text)

    def test_2cc83fc1_builders_wait_for_checks(self):
        from tests.test_agent_shared_sections import AGENTS
        root = os.path.join(os.path.dirname(__file__), "..")
        for name in AGENTS:
            with open(os.path.join(root, "agents", name)) as f:
                text = f.read()
            for want in ("timeout 1800 gh pr checks <url> --watch", "--pr-url", "never `--admin`", "no CI",
                         "mergeStateStatus"):
                self.assertIn(want, text, name)
        with open(os.path.join(root, "plugins", "kit-code", "skills", "dev-loop", "SKILL.md")) as f:
            text = f.read()
        self.assertIn("gh pr checks --watch", text)
        self.assertIn("never `--admin`", text)
        self.assertIn("--pr-url", text)


if __name__ == "__main__":
    unittest.main()
