"""Step 6: the listener starts the Taskmaster. Every 10 minutes one claim, outside the build slots; a running check
survives a restart; a run that ends without a result is tried once more. Memhub3 and a fake launcher."""
import json
import os
from unittest import mock

from opsctl import agents, checks, checksite, state
from opsctl.hub import HubError
from tests.fakes import FakeHandle
from tests.test_listener import T0, Case

SHA = "a" * 40
H = 3600
LONG = 10 ** 6


def facts(**kw):
    return dict({"prs": [], "waits": [], "docs_only": False, "versions": {"me/app": SHA}, "unrecorded": [],
                 "problems": []}, **kw)


class TaskmasterCase(Case):
    def setUp(self):
        super().setUp()
        self.facts = facts()
        self.stopped, self.lines = [], []
        for target, name, fake in ((checks, "facts", lambda *a, **kw: self.facts),
                                   (checksite, "stop", lambda jid, *a, **kw: self.stopped.append(jid))):
            p = mock.patch.object(target, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def make(self, **kw):
        return super().make(**dict({"taskmaster": True, "gh": lambda repo, argv: (1, ""),
                                    "log": lambda m: self.lines.append(m)}, **kw))

    def finished(self, waited=0):
        jid = self.approved()
        self.w.jobs[jid]["state"] = "done"
        self.w.queue_check(jid)
        self.w.checks[-1]["queued_at"] = T0 - waited
        return jid

    def roles(self):
        return [env["OPSCTL_ROLE"] for _, env in self.launcher.launched]

    def claims(self):
        return [c for c in self.hub.calls if c[0] == "claim_check"]


class Start(TaskmasterCase):
    def test_busy_builders_hold_a_check_back_until_it_waited_6_hours_and_it_takes_no_build_slot(self):
        self.launcher.add(FakeHandle(ticks=LONG, pid=1), FakeHandle(ticks=LONG, pid=2))
        self.approved()
        self.run_for(5)
        self.assertEqual(self.roles(), ["builder"])
        jid = self.finished(waited=5 * H)
        self.run_for(700)
        self.assertEqual(self.roles(), ["builder"])
        self.w.checks[0]["queued_at"] = self.w.now - 6 * H
        self.run_for(700)
        self.assertEqual(self.roles(), ["builder", "taskmaster"])
        self.assertNotIn(jid, self.L.slots)
        self.assertIn("%s:taskmaster" % jid, self.L.aux)
        self.assertEqual({c[1] for c in self.claims()}, {False})

    def test_an_approved_job_that_waits_is_not_idle(self):
        self.L.max_builds = 0
        self.approved()
        self.finished(waited=5 * H)
        self.run_for(700)
        self.assertEqual(self.launcher.launched, [])
        self.assertEqual({c[1] for c in self.claims()}, {False})

    def test_an_idle_lane_starts_it_at_once_with_the_facts_and_the_token_in_its_env_only(self):
        self.launcher.add(FakeHandle(ticks=LONG, pid=1))
        self.facts = facts(problems=["connection cloudflare: failed"])
        jid = self.finished()
        self.run_for(5)
        cmd, env = self.launcher.launched[0]
        self.assertEqual((env["OPSCTL_ROLE"], env["OPSCTL_JOB_ID"], env["OPSCTL_CHECK_ID"]),
                         ("taskmaster", jid, self.w.checks[0]["id"]))
        self.assertEqual(env["OPSCTL_CHECK_TOKEN"], self.w.checks[0]["token"])
        self.assertIn("connection cloudflare: failed", cmd.stdin)
        self.assertNotIn(env["OPSCTL_CHECK_TOKEN"], cmd.stdin + " ".join(cmd.argv) + "\n".join(self.lines))

    def test_the_code_checks_know_the_jobs_repo_for_a_job_without_prs(self):
        self.finished()
        self.launcher.add(FakeHandle(ticks=LONG, pid=1))
        with mock.patch.object(checks, "facts", return_value=facts()) as f:
            self.run_for(5)
        self.assertEqual(f.call_args.kwargs["repo"], "me/app")

    def test_the_code_checks_get_a_pr_that_was_dropped_since_github_may_have_reopened_and_merged_it(self):
        jid, prs = self.finished(), ["https://github.com/me/app/pull/%d" % n for n in (1, 2)]
        self.w.jobs[jid].update(pr_urls=prs, holder=self.hub.id)
        self.hub.progress(jid, agents.dropped_entry(prs[1], "superseded"))
        self.launcher.add(FakeHandle(ticks=LONG, pid=1))
        with mock.patch.object(checks, "facts", return_value=facts()) as f:
            self.run_for(5)
        self.assertEqual(f.call_args.args[0], prs)

    def project(self, **kw):
        """A managed project at its end: (the check's job, the PRs of its two finished sections and one finished change)."""
        jid, prs = self.finished(), ["https://github.com/me/app/pull/%d" % n for n in (1, 2, 3, 4)]
        done, change, dropped = self.approved(), self.approved(), self.approved()
        pid = self.w.create_project("personal", "P", ["me/app"], state="active", sections=[
            {"key": "a", "job_id": done}, {"key": "b", "job_id": jid}])
        self.w.projects[pid].update(dict({"mode": "managed", "goal": "GOAL: the owner can pay", "verify_requested_at": T0}, **kw))
        for j, own, state in ((jid, prs[:1], "done"), (done, prs[1:2], "done"), (change, prs[2:3], "done"),
                              (dropped, prs[3:], "failed")):
            self.w.jobs[j].update(pr_urls=own, state=state, project_id=pid, project_role="change" if j == change else "section")
        return jid, prs[:3]

    def looked_at(self):
        """(the PRs the facts are about, the run's prompt)."""
        self.launcher.add(FakeHandle(ticks=LONG, pid=1))
        with mock.patch.object(checks, "facts", return_value=facts()) as f:
            self.run_for(5)
        return f.call_args.args[0], self.launcher.launched[0][0].stdin

    def test_the_check_at_a_managed_projects_end_covers_its_goal_and_the_prs_of_all_its_done_jobs(self):
        for end in ({}, {"verify_requested_at": None, "state": "done"}):
            with self.subTest(end=end):
                self.setUp()
                jid, prs = self.project(**end)
                got, prompt = self.looked_at()
                self.assertEqual(sorted(got), prs)
                self.assertEqual(got[0], prs[0], "the checked job's own PR comes first")
                self.assertIn(agents.data_block("goal", "GOAL: the owner can pay"), prompt)

    def test_a_recheck_before_the_projects_end_and_a_classic_projects_check_cover_their_own_job(self):
        for kw in ({"verify_requested_at": None}, {"mode": "classic"}):
            with self.subTest(kw=kw):
                self.setUp()
                jid, prs = self.project(**kw)
                got, prompt = self.looked_at()
                self.assertEqual(got, prs[:1])
                self.assertNotIn("GOAL", prompt)

    def test_only_a_managed_project_is_read_in_full_and_a_classic_one_the_poll_knows_not_at_all(self):
        for state, small in (("active", 0), ("done", 1)):
            with self.subTest(state=state):
                self.setUp()
                self.project(mode="classic", state=state)
                scope, reads = checks.scope, []

                def counted(*a, **kw):
                    was = len(self.hub.calls)
                    out = scope(*a, **kw)
                    reads.extend(c[0] for c in self.hub.calls[was:] if c[0] in ("get_project", "board"))
                    return out
                with mock.patch.object(checks, "scope", counted):
                    self.looked_at()
                self.assertEqual(reads, ["board"] * small)

    def test_a_project_that_cannot_be_read_gives_the_check_back(self):
        self.project()
        with mock.patch.object(self.hub, "get_project", side_effect=HubError("down", 503)):
            self.run_for(5)
        self.assertEqual((self.launcher.launched, self.w.checks[0]["state"]), ([], "waiting"))

    def test_a_hub_that_cannot_be_read_uses_up_no_try_of_the_check(self):
        self.project()
        for read in ("get_project", "job"):
            with self.subTest(read=read), mock.patch.object(self.hub, read, side_effect=HubError("down", 503)):
                self.run_for(3 * H)
                self.assertEqual((self.launcher.launched, self.w.checks[0]["state"], self.w.checks[0]["tries"]), ([], "waiting", 0))

    def test_a_check_the_hub_could_not_take_back_at_once_still_uses_up_no_try(self):
        self.project()
        down = HubError("down", 503)
        with mock.patch.object(self.hub, "get_project", side_effect=down):
            with mock.patch.object(self.hub, "release_check", side_effect=down):
                self.run_for(5)
            self.run_for(60)
        self.assertEqual((self.w.checks[0]["state"], self.w.checks[0]["tries"]), ("waiting", 0))

    def test_a_project_that_stays_unreadable_for_a_day_uses_up_the_tries(self):
        self.project()
        with mock.patch.object(self.hub, "get_project", side_effect=HubError("down", 503)):
            self.run_for(23 * H)
            self.assertEqual((self.w.checks[0]["state"], self.w.checks[0]["tries"]), ("waiting", 0))
            self.run_for(4 * H)
        self.assertEqual((self.w.checks[0]["state"], self.w.checks[0]["outcome"]), ("settled", "cannot_verify"))

    def test_a_job_the_hub_does_not_know_uses_up_a_try(self):
        self.project()
        with mock.patch.object(self.hub, "get_project", side_effect=HubError("no such project", 404)):
            self.run_for(5)
        self.assertEqual(self.w.checks[0]["tries"], 1)

    def test_an_old_reading_of_the_mode_does_not_decide_what_the_check_covers(self):
        jid, prs = self.project(state="done")
        self.L.project_modes[self.w.jobs[jid]["project_id"]] = (self.w.now - 601, "classic")
        self.assertEqual(sorted(self.looked_at()[0]), prs)

    def test_a_job_still_not_live_after_a_day_runs_with_the_reasons_for_check_result(self):
        why = "https://github.com/me/app/pull/1 is merged as abc but not live: def runs"
        for waits in ([why], []):
            with self.subTest(waits=waits):
                self.launcher.add(FakeHandle(ticks=20, pid=1))
                self.facts = facts(waits=waits)
                self.finished(waited=25 * H)
                self.run_for(700)
                self.assertEqual(json.loads(self.launcher.launched[-1][1]["OPSCTL_CHECK_NOT_READY"]), waits)

    def test_one_claim_in_10_minutes_and_none_while_a_taskmaster_runs(self):
        self.run_for(1790)
        self.assertEqual(len(self.claims()), 3)
        self.launcher.add(FakeHandle(ticks=LONG, pid=1))
        self.finished(), self.finished()
        self.run_for(1800)
        self.assertEqual(self.roles(), ["taskmaster"])
        self.assertEqual(len(self.claims()), 4)

    def test_nothing_starts_near_the_usage_limit_or_before_it_resets(self):
        self.finished(waited=9 * H)
        self.usage.near = True
        self.run_for(700)
        self.usage.near = False
        self.L.usage_until = self.w.now + 5000
        self.run_for(700)
        self.assertEqual((self.launcher.launched, self.claims()), ([], []))

    def test_a_job_that_is_not_live_waits_an_hour_and_the_next_one_is_looked_at_in_the_same_poll(self):
        first, second = self.finished(waited=10), self.finished()
        seen = iter([facts(waits=["PR is open"]), facts()])
        self.launcher.add(FakeHandle(ticks=LONG, pid=1))
        with mock.patch.object(checks, "facts", lambda *a, **kw: next(seen)):
            self.run_for(5)
        self.assertEqual(self.launcher.launched[0][1]["OPSCTL_JOB_ID"], second)
        a = next(c for c in self.w.checks if c["job_id"] == first)
        self.assertEqual((a["state"], a["tries"], a["reason"]), ("waiting", 0, "PR is open"))

    def test_a_hub_without_the_routes_is_logged_once(self):
        self.w.check_routes = False
        self.run_for(2000)
        self.assertEqual(self.launcher.launched, [])
        self.assertEqual(len([m for m in self.lines if "taskmaster" in m.lower()]), 1)

    def test_a_hub_over_its_daily_read_limit_is_not_asked_again_before_the_reset(self):
        from opsctl.hub import HubError
        quota = HubError("503", 503, {"error": "d1_quota"}, retry_after=5000)
        with mock.patch.object(self.hub, "claim_check", side_effect=quota) as claim:
            self.run_for(4900)
            self.assertEqual(claim.call_count, 1)
            self.run_for(200)
            self.assertEqual(claim.call_count, 2)

    def test_a_listener_whose_claims_stopped_on_a_lane_mismatch_never_asks(self):
        self.finished()
        self.L.paused = "the hub gave a job of another lane"
        self.run_for(700)
        self.assertEqual(self.claims(), [])

    def test_a_listener_without_the_switch_never_asks(self):
        self.finished()
        self.run_for(700, L=self.make(taskmaster=False))
        self.assertEqual(self.claims(), [])


class End(TaskmasterCase):
    def test_a_run_without_a_result_is_tried_once_more_then_cannot_verify(self):
        self.launcher.add(FakeHandle(ticks=20, pid=1), FakeHandle(ticks=20, pid=2))
        jid = self.finished()
        scratch = os.path.join(self.sd, "taskmaster", jid)
        os.makedirs(scratch)
        self.run_for(1500)
        self.assertEqual(self.roles(), ["taskmaster"] * 2)
        c = self.w.checks[0]
        self.assertEqual((c["state"], c["outcome"]), ("settled", "cannot_verify"))
        self.assertIn("without a result", c["reason"])
        self.assertEqual(self.stopped, [jid, jid])
        self.assertFalse(os.path.exists(scratch))

    def test_a_run_that_recorded_its_result_is_left_as_it_is(self):
        self.launcher.add(FakeHandle(ticks=100, pid=1))
        self.finished()
        self.run_for(5)
        c = self.w.checks[0]
        self.hub.settle_check(c["id"], {"token": c["token"], "outcome": "cannot_verify", "reason": "no safe way",
                                        "versions": {}, "items": [], "cleaned_up": True})
        self.run_for(700)
        self.assertEqual((c["state"], c["reason"], self.roles()), ("settled", "no safe way", ["taskmaster"]))
        self.assertIsNone(self.L.check)

    def test_a_run_is_stopped_after_60_minutes(self):
        h = FakeHandle(ticks=LONG, pid=1)
        self.launcher.add(h, FakeHandle(ticks=LONG, pid=2))
        self.finished()
        self.run_for(3590)
        self.assertFalse(h.killed)
        self.run_for(100)
        self.assertTrue(h.killed)
        self.assertEqual((self.roles(), self.w.checks[0]["tries"]), (["taskmaster"] * 2, 2))

    def test_a_stop_on_the_usage_limit_counts_no_try(self):
        self.launcher.add(FakeHandle(ticks=20, pid=1))
        self.finished()
        with mock.patch.object(self.L, "_limit_hit", lambda log, now: now + 60):
            self.run_for(100)
        c = self.w.checks[0]
        self.assertEqual((c["state"], c["tries"]), ("waiting", 0))

    def test_a_run_that_cannot_start_counts_a_try(self):
        self.finished()
        with mock.patch.object(self.L, "prepare", side_effect=RuntimeError("clone failed")):
            self.run_for(1500)
        c = self.w.checks[0]
        self.assertEqual((c["state"], c["outcome"], c["tries"]), ("settled", "cannot_verify", 2))

    def test_a_hub_that_is_away_when_the_run_ends_is_told_later(self):
        self.launcher.add(FakeHandle(ticks=20, pid=1))
        self.finished()
        self.run_for(5)
        from opsctl.hub import Unreachable
        with mock.patch.object(self.hub, "release_check", side_effect=Unreachable("no hub")):
            self.run_for(100)
        self.assertEqual(self.w.checks[0]["state"], "checking")
        self.run_for(60)
        self.assertEqual((self.w.checks[0]["state"], self.w.checks[0]["tries"]), ("waiting", 1))


class Secrets(TaskmasterCase):
    def test_the_claude_token_goes_to_no_command_that_code_runs(self):
        envs = []
        L = self.make(env={"PATH": "/bin", "CLAUDE_CODE_OAUTH_TOKEN": "secret-login"})
        self.launcher.add(FakeHandle(ticks=20, pid=1))
        self.finished()
        with mock.patch.object(checks, "facts", lambda prs, gh, env, *a, **kw: envs.append(env) or facts()), \
                mock.patch.object(checksite, "stop", lambda jid, env, *a, **kw: envs.append(env)):
            self.run_for(100, L=L)
        self.assertEqual(len(envs), 2)
        self.assertNotIn("secret-login", str(envs))


class Restart(TaskmasterCase):
    def test_a_restarted_listener_keeps_the_running_check_and_starts_no_second_run(self):
        self.launcher.add(FakeHandle(ticks=LONG, pid=77))
        jid = self.finished()
        self.finished()
        self.run_for(5)
        self.assertEqual(state.load(self.sd)["listener"]["check"]["job_id"], jid)
        self.alive[77] = True
        again = self.make()
        self.run_for(1300, L=again)
        self.assertEqual(self.roles(), ["taskmaster"])
        self.assertEqual(self.w.checks[0]["state"], "checking")
        self.alive[77] = False
        self.launcher.add(FakeHandle(ticks=LONG, pid=78))
        self.run_for(60, L=again)
        self.assertEqual((self.roles(), self.w.checks[0]["tries"]), (["taskmaster"] * 2, 2))

    def test_a_run_that_ended_while_the_listener_was_down_counts_a_try(self):
        self.launcher.add(FakeHandle(ticks=LONG, pid=77), FakeHandle(ticks=LONG, pid=78))
        self.finished()
        self.run_for(5)
        self.run_for(60, L=self.make())
        self.assertEqual(self.w.checks[0]["tries"], 2)
        self.assertEqual(self.roles(), ["taskmaster"] * 2)
