"""The listener watches CI on a hub job's PR once its Builder has stopped: green is left alone, a red PR behind its
base gets the branch updated, anything else red gets Devops through the devops flag, again and again with a back-off
that grows every ci_fix_attempts tries; never a HELPMEE. Stubbed gh and an in-memory hub; no live services."""
import json
import os
import re
import unittest

from tests.fakes import FakeHandle, RepoReads, agent_of
from tests.test_listener import Case

URL = "https://github.com/me/app/pull/80"
HEAD = "a" * 40
NEW = "b" * 40


def check(name, conclusion="SUCCESS", status="COMPLETED"):
    return {"__typename": "CheckRun", "name": name, "status": status, "conclusion": conclusion,
            "detailsUrl": "https://github.com/me/app/actions/runs/9/job/%s" % name, "completedAt": "2026-11-28T01:00:00Z"}


RED = [check("gitleaks"), check("verify", "FAILURE")]
GREEN = [check("gitleaks"), check("verify")]
PENDING = [check("gitleaks"), check("verify", None, "IN_PROGRESS")]


class FakeGh:
    """gh(repo, argv) -> (rc, stdout). views: PR url -> `gh pr view --json` dict."""

    def __init__(self):
        self.calls, self.views, self.behind, self.update_rc, self.fail, self.raw = [], {}, 0, 0, False, None
        self.listed = []  # rows `gh pr list` answers
        self.repo = RepoReads()

    def __call__(self, repo, argv):
        known = None if self.fail else self.repo(argv)
        if known:
            return known
        self.calls.append((repo, list(argv)))
        if self.fail:
            return 1, ""
        if argv[:2] == ["pr", "list"]:
            if "-R" not in argv:
                return 1, "failed to run git: fatal: not a git repository"  # the listener runs in no repo's checkout
            here = "https://github.com/%s/pull/" % argv[argv.index("-R") + 1]
            return 0, json.dumps([r for r in self.listed if str(r.get("url")).startswith(here)]
                                 if isinstance(self.listed, list) else self.listed)
        if argv[:2] == ["pr", "view"]:
            if self.raw is not None:
                return 0, self.raw
            v = self.views.get(argv[2])
            return (0, json.dumps(v)) if v is not None else (1, "HTTP 404: Not Found")
        if argv[0] == "api" and "/compare/" in argv[1]:
            return 0, "%d\n" % self.behind
        if argv[:3] == ["api", "-X", "PUT"]:
            if self.update_rc == 0:
                for v in self.views.values():
                    v.update(headRefOid=NEW, statusCheckRollup=PENDING)
                self.behind = 0
            return self.update_rc, "{}" if self.update_rc == 0 else "HTTP 422: conflict"
        return 2, ""

    def writes(self):
        return [c for c in self.calls if c[1][:3] == ["api", "-X", "PUT"] or c[1][:2] == ["pr", "merge"]]

    def views_of(self, pr):
        return [c for c in self.calls if c[1][:3] == ["pr", "view", pr]]


class WatchCase(Case):
    def setUp(self):
        self.gh = FakeGh()
        self.logs = []
        super().setUp()

    def make(self, **kw):
        kw.setdefault("gh", self.gh)
        kw.setdefault("log", self.logs.append)
        return super().make(**kw)

    def review_job(self, checks=RED, pr=URL, builder_ticks=20, rc=1, **view):
        """rc 1: the Builder's slot goes dead (parked); rc 0 would auto-resume it (AutoResumeReviewTest)."""
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=builder_ticks, rc=rc, pid=900))
        self.run_for(10)
        self.hub.report(jid, "PR open", state="review", pr_url=pr)
        v = {"state": "OPEN", "headRefName": "ops/%s" % jid, "headRefOid": HEAD, "baseRefName": "main",
             "isCrossRepository": False, "mergeable": "MERGEABLE", "statusCheckRollup": checks}
        v.update(view)
        self.gh.views[pr] = v
        return jid

    def flags(self, jid, kind):
        return [f for f in self.w.flags if f["job_id"] == jid and f["kind"] == kind]

    def notes(self, jid):
        return [p["text"] for p in self.w.progress if p["job_id"] == jid and p["text"].startswith("CI")]

    def devops_launches(self):
        return [c for c, e in self.launcher.launched if agent_of(c) == "devops"]

    def devops_done(self, jid):
        """Devops ended its run and cleared its flag (it fixed nothing the PR shows)."""
        for h in self.L.aux_handles.values():
            h.kill()
        self.hub.clear_flag(jid, "devops")


class GreenTest(WatchCase):
    def test_AC_2_1_green_pr_gets_no_action(self):
        jid = self.review_job(GREEN)
        self.run_for(900)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertTrue(self.gh.views_of(URL), "the listener never looked at the PR")
        self.assertEqual(self.gh.writes(), [])
        self.assertEqual([f for f in self.w.flags if f["job_id"] == jid], [])
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertEqual(self.notes(jid), [])

    def test_AC_2_1_checks_are_polled_not_in_a_tight_loop(self):
        self.review_job(GREEN)
        self.run_for(900)
        self.assertLessEqual(len(self.gh.views_of(URL)), 900 // 60 + 1)


class BehindTest(WatchCase):
    def test_AC_2_2_behind_red_pr_gets_its_branch_updated_not_devops(self):
        jid = self.review_job(RED)
        self.gh.behind = 3
        self.run_for(600)
        puts = self.gh.writes()
        self.assertEqual(len(puts), 1, puts)
        repo, argv = puts[0]
        self.assertEqual(repo, "me/app")
        self.assertEqual(argv[:4], ["api", "-X", "PUT", "repos/me/app/pulls/80/update-branch"])
        self.assertIn("expected_head_sha=%s" % HEAD, argv)
        self.assertEqual(self.flags(jid, "devops"), [])
        self.assertEqual(self.devops_launches(), [])
        self.assertTrue(any("updated the branch" in n and URL in n and "verify" in n for n in self.notes(jid)),
                        self.notes(jid))

    def test_AC_2_2_after_the_update_green_is_noted_and_nothing_else_runs(self):
        jid = self.review_job(RED)
        self.gh.behind = 3
        self.run_for(300)
        self.gh.views[URL]["statusCheckRollup"] = GREEN
        self.run_for(600)
        self.assertEqual(len(self.gh.writes()), 1)
        self.assertEqual(self.flags(jid, "devops"), [])
        self.assertTrue(any("green" in n for n in self.notes(jid)), self.notes(jid))

    def test_AC_2_2_no_force_anywhere(self):
        self.review_job(RED)
        self.gh.behind = 3
        self.run_for(600)
        for _, argv in self.gh.calls:
            self.assertFalse([a for a in argv if "force" in a.lower()], argv)
            for i, a in enumerate(argv):  # gh api -f is a form field; it may only carry the expected head sha
                if a == "-f":
                    self.assertTrue(argv[i + 1].startswith("expected_head_sha="), argv)


class RedTest(WatchCase):
    def test_AC_2_3_red_pr_starts_devops_once_with_the_failing_checks(self):
        jid = self.review_job(RED)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=901))
        self.run_for(1500)
        self.assertEqual(len(self.flags(jid, "devops")), 1)
        reason = self.flags(jid, "devops")[0]["reason"]
        self.assertIn(URL, reason)
        self.assertIn("verify", reason)
        self.assertEqual(len(self.devops_launches()), 1)
        text = self.devops_launches()[0].stdin
        for want in ("me/app", URL, "ops/%s" % jid, "verify", "https://github.com/me/app/actions/runs/9/job/verify"):
            self.assertIn(want, text)
        self.assertNotIn("gitleaks\n", text.split("Failing checks")[-1].split("<<<end")[0])
        self.assertEqual(self.gh.writes(), [])
        self.assertTrue(any("Devops" in n and URL in n for n in self.notes(jid)), self.notes(jid))

    def test_AC_2_3_same_red_result_after_devops_waits_for_ci(self):
        jid = self.review_job(RED)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=902))
        self.run_for(200)
        acted = self.L.ci[URL]["acted_at"]
        self.devops_done(jid)
        from opsctl import listener
        self.run_for(int(acted + listener.CI_SETTLE - self.w.now) - 60)
        self.assertEqual(len(self.flags(jid, "devops")), 1)
        self.assertEqual(len(self.devops_launches()), 1)

    def test_AC_2_3_conflicting_pr_goes_to_devops_without_an_update(self):
        jid = self.review_job(GREEN, mergeable="CONFLICTING")
        self.gh.behind = 4
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=903))
        self.run_for(300)
        self.assertEqual(self.gh.writes(), [])
        self.assertEqual(len(self.flags(jid, "devops")), 1)
        self.assertIn("conflict", self.flags(jid, "devops")[0]["reason"])

    def test_AC_2_3_failed_update_falls_back_to_devops(self):
        jid = self.review_job(RED)
        self.gh.behind, self.gh.update_rc = 2, 1
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=904))
        self.run_for(300)
        self.assertEqual(len(self.gh.writes()), 1)
        self.assertEqual(len(self.flags(jid, "devops")), 1)
        self.assertTrue(any("update-branch" in m and "HTTP 422" in m for m in self.logs), self.logs)

    def test_failed_read_logs_gh_reason(self):
        self.review_job(RED)
        self.gh.views.clear()
        self.run_for(120)
        self.assertTrue(any("cannot read" in m and "HTTP 404" in m for m in self.logs), self.logs)


class LimitTest(WatchCase):
    def reflags(self, attempts, waits):
        """A PR that stays red: Devops ends each try without a fix. waits: the expected gap (s) before each re-flag."""
        self.L = self.make(ci_attempts=attempts)
        jid = self.review_job(RED)
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, pid=910 + i) for i in range(len(waits) + 1)])
        self.run_for(200)
        for tries, wait in enumerate(waits, 1):
            self.assertEqual(len(self.flags(jid, "devops")), tries)
            acted = self.L.ci[URL]["acted_at"]
            self.devops_done(jid)
            self.run_for(int(acted + wait - self.w.now) - 120)
            self.assertEqual(len(self.flags(jid, "devops")), tries, "flagged inside the back-off window (try %d)" % tries)
            self.run_for(300)
        self.assertEqual(len(self.flags(jid, "devops")), len(waits) + 1)
        self.assertEqual(len(self.devops_launches()), len(waits) + 1)
        self.assertEqual(self.flags(jid, "helpmee"), [])
        self.assertFalse([n for n in self.notes(jid) if "owner" in n], self.notes(jid))
        return jid

    def test_AC_2_4_red_pr_is_reflagged_to_devops_with_back_off_never_helpmee(self):
        jid = self.reflags(2, [900, 1800, 1800, 3600, 3600])
        waits = [(re.findall(r"back-off: next try in (\d+) min", n) or [None])[0]
                 for n in self.notes(jid) if "Devops is asked" in n]
        self.assertEqual(waits, [None, "30", "30", "60", "60", "120"], self.notes(jid))

    def test_AC_2_4_back_off_is_capped_at_16x(self):
        self.reflags(1, [1800, 3600, 7200, 14400, 14400])

    def test_AC_2_4_branch_update_then_still_red_goes_to_devops_not_helpmee(self):
        from opsctl import listener
        self.L = self.make(ci_attempts=1)
        jid = self.review_job(RED)
        self.gh.behind = 3
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=920))
        self.run_for(300)
        self.gh.views[URL]["statusCheckRollup"] = RED  # still red after the update
        self.run_for(2 * listener.CI_SETTLE + 300)
        self.assertEqual(len(self.gh.writes()), 1)
        self.assertEqual(len(self.flags(jid, "devops")), 1)
        self.assertEqual(self.flags(jid, "helpmee"), [])

    def test_AC_2_4_conflict_again_after_main_moves_goes_to_devops_every_round(self):
        jid = self.review_job(GREEN, mergeable="CONFLICTING")
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, pid=930 + i) for i in range(7)])
        self.run_for(200)
        for i in range(5):  # Devops merged main and pushed; main moved again: a new head that conflicts again
            self.assertEqual(len(self.flags(jid, "devops")), i + 1)
            self.devops_done(jid)
            self.gh.views[URL]["headRefOid"] = "%x" % i * 40
            self.run_for(2000)
        self.assertEqual(len(self.flags(jid, "devops")), 6)
        self.assertIn("conflict", self.flags(jid, "devops")[-1]["reason"])
        self.assertEqual(self.flags(jid, "helpmee"), [])
        self.assertEqual(self.gh.writes(), [])

    def test_AC_2_4_green_resets_the_back_off(self):
        self.L = self.make(ci_attempts=1)
        jid = self.review_job(RED)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=940), FakeHandle(ticks=30, rc=1, pid=942),  # Devops, then the
                          FakeHandle(ticks=10 ** 6, pid=941))  # Builder resumed once green, then Devops again
        self.run_for(200)
        self.assertEqual(len(self.flags(jid, "devops")), 1)
        acted = self.L.ci[URL]["acted_at"]
        self.devops_done(jid)
        self.gh.views[URL].update(headRefOid=NEW, statusCheckRollup=GREEN)
        self.run_for(200)
        self.assertEqual(self.L.ci[URL]["attempts"], 0)
        self.gh.views[URL].update(headRefOid="c" * 40, statusCheckRollup=RED)
        self.run_for(200)
        self.assertLess(self.w.now - acted, 900)
        self.assertEqual(len(self.flags(jid, "devops")), 2, "a red after green waited for the old back-off")


    def test_AC_2_4_a_new_failure_still_waits_out_the_back_off(self):
        self.L = self.make(ci_attempts=1)
        jid = self.review_job(RED)
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, pid=970 + i) for i in range(2)])
        self.run_for(200)
        acted = self.L.ci[URL]["acted_at"]
        self.devops_done(jid)
        self.gh.views[URL]["headRefOid"] = NEW  # Devops pushed; the new head fails too
        self.run_for(int(acted + 1800 - self.w.now) - 120)
        self.assertEqual(len(self.flags(jid, "devops")), 1)
        self.run_for(300)
        self.assertEqual(len(self.flags(jid, "devops")), 2)

    def test_AC_2_4_devops_flag_the_hub_refused_is_retried_on_the_next_poll(self):
        from opsctl.hub import HubError
        self.L = self.make(ci_attempts=1)
        jid = self.review_job(RED)
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, pid=950 + i) for i in range(2)])
        self.run_for(200)
        acted = self.L.ci[URL]["acted_at"]
        self.devops_done(jid)
        real, refused = self.hub.set_flag, []

        def once(*a):
            if not refused:
                refused.append(a)
                raise HubError("500", 500, {})
            return real(*a)
        self.hub.set_flag = once
        self.run_for(int(acted + 1800 - self.w.now) + 200)
        self.assertEqual(len(refused), 1)
        self.assertEqual(len(self.flags(jid, "devops")), 2, "a refused flag restarted the back-off")


class ScopeTest(WatchCase):
    def quiet(self, jid):
        self.assertEqual(self.gh.writes(), [])
        self.assertEqual([f for f in self.w.flags if f["job_id"] == jid], [])
        self.assertEqual(self.devops_launches(), [])

    def test_AC_2_5_running_builder_is_left_to_watch_its_own_ci(self):
        jid = self.review_job(RED, builder_ticks=10 ** 6)
        self.run_for(900)
        self.assertEqual(self.L.slots[jid]["state"], "running")
        self.quiet(jid)

    def test_AC_2_5_pending_waits(self):
        jid = self.review_job(PENDING)
        self.gh.behind = 3
        self.run_for(900)
        self.quiet(jid)

    def test_AC_2_5_closed_pr(self):
        jid = self.review_job(RED, state="CLOSED")
        self.run_for(600)
        self.quiet(jid)

    def test_AC_2_5_pr_on_another_repo_is_never_read(self):
        other = "https://github.com/someone/else/pull/3"
        jid = self.review_job(RED, pr=other)
        self.run_for(600)
        self.quiet(jid)
        self.assertEqual(self.gh.views_of(other), [])

    def test_AC_2_5_cross_repo_pr(self):
        jid = self.review_job(RED, isCrossRepository=True)
        self.run_for(600)
        self.quiet(jid)

    def test_AC_2_5_head_branch_not_the_jobs(self):
        jid = self.review_job(RED, headRefName="owner/own-work")
        self.run_for(600)
        self.quiet(jid)

    def test_AC_2_5_another_lanes_job_is_never_read(self):
        job = {"id": "x9", "flow": "v3", "lane": "work", "state": "review", "repo": "me/app", "pr_url": URL,
               "flags": [], "questions": [], "progress": []}
        self.L.slots["x9"] = {"job_id": "x9", "role": "builder", "state": "dead", "dead_at": 0, "repos": ["me/app"]}
        self.L.on_poll([job], self.w.now)
        self.assertEqual(self.gh.calls, [])

    def test_AC_2_5_no_gh_no_watch(self):
        jid = self.review_job(RED)
        self.L = self.make(gh=None)
        self.run_for(600)
        self.assertEqual(self.gh.calls, [])
        self.assertEqual(self.flags(jid, "devops"), [])


class WatchdogTest(WatchCase):
    def watchdog(self, now):
        from opsctl import watchdog
        return watchdog.run(self.hub, self.sd, now, out=open(os.devnull, "w"), mtime=lambda p: now,
                            pid_alive=lambda pid, sid: False)

    def test_AC_2_6_dead_review_slot_under_a_ci_fix_is_not_stalled(self):
        jid = self.review_job(RED)
        self.gh.behind = 3
        self.run_for(700)  # branch updated, CI pending, the Builder slot dead for over 5 min
        self.assertEqual(len(self.gh.writes()), 1)
        self.watchdog(self.w.now)
        self.assertEqual(self.flags(jid, "stalled"), [])

    def test_AC_2_6_dead_review_slot_with_green_ci_is_stalled_as_before(self):
        jid = self.review_job(GREEN)
        self.run_for(700)
        self.watchdog(self.w.now)
        self.assertEqual(len(self.flags(jid, "stalled")), 1)


    def test_AC_2_6_dead_review_slot_in_a_long_back_off_is_not_stalled(self):
        self.L = self.make(ci_attempts=1)
        jid = self.review_job(RED)
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, pid=960 + i) for i in range(3)])
        self.run_for(200)
        for wait in (1800, 3600):
            self.devops_done(jid)
            self.run_for(wait + 100)
        self.assertEqual(len(self.flags(jid, "devops")), 3)
        self.devops_done(jid)
        self.run_for(5000)  # the next try waits 2h; the Builder slot is dead all along
        self.watchdog(self.w.now)
        self.assertEqual(self.flags(jid, "stalled"), [])


class HoldDeadTest(WatchCase):
    def test_AC_2_8_review_job_with_open_pr_is_never_completed_failed(self):
        self.L = self.make(hold_dead=1800)
        jid = self.review_job(PENDING)
        self.run_for(1800 + 600)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertNotIn(("complete", jid, "failed"), self.hub.calls)
        self.assertEqual(self.w.jobs[jid]["state"], "review")


class AutoResumeReviewTest(WatchCase):
    """A Builder that exits rc 0 with its job in review and the next move its own is resumed in its session."""

    def builders(self):
        return [c for c, e in self.launcher.launched if agent_of(c) == "ops-builder"]

    def test_review_with_an_open_pr_resumes_the_builder(self):
        jid = self.review_job(GREEN, rc=0)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=901))
        self.run_for(60)
        b = self.builders()
        self.assertEqual(len(b), 2)
        self.assertEqual(b[1].argv[b[1].argv.index("--resume") + 1], b[0].argv[b[0].argv.index("--session-id") + 1])
        self.assertEqual(self.L.slots[jid]["state"], "running")

    def test_review_waiting_on_qa_kevin_is_parked(self):
        from opsctl import qa
        self.L = self.make(qa_kevin=True)
        jid = self.review_job(GREEN, rc=0, isDraft=True)
        self.hub.progress(jid, qa.request_entry(URL, HEAD))
        self.run_for(60)
        self.assertEqual(len(self.builders()), 1)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertTrue(self.L._parked(self.w.view(self.w.jobs[jid])))

    def test_review_with_auto_merge_armed_is_parked(self):
        jid = self.review_job(GREEN, rc=0, autoMergeRequest={"mergeMethod": "SQUASH"})
        self.run_for(60)
        self.assertEqual(len(self.builders()), 1)
        self.assertEqual(self.L.slots[jid]["state"], "dead")

    def test_unreadable_pr_is_parked(self):
        jid = self.review_job(GREEN, rc=0)
        self.gh.fail = True
        self.run_for(60)
        self.assertEqual(len(self.builders()), 1)
        self.assertEqual(self.L.slots[jid]["state"], "dead")

    def test_three_exits_in_review_set_stalled(self):
        jid = self.review_job(GREEN, rc=0)
        self.launcher.add(*[FakeHandle(ticks=30, rc=0, pid=910 + i) for i in range(2)])
        self.run_for(600)
        self.assertEqual(len(self.builders()), 3)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        stalled = [f["reason"] for f in self.flags(jid, "stalled")]
        self.assertEqual(len(stalled), 1)
        self.assertIn("cap", stalled[0])
        self.assertIn("review", stalled[0])

    def test_an_answer_given_while_waiting_in_resume_reaches_the_builder(self):
        jid, busy = self.waiting_for_room()
        self.w.questions.append({"id": "q9", "job_id": jid, "text": "Blue or green?", "answer": "Use blue.",
                                 "asked_at": self.w.now, "answered_at": self.w.now, "audience": "steven",
                                 "answered_by": "steven"})
        self.run_for(30)  # a poll reads the answer
        busy.kill()
        self.run_for(60)
        self.assertEqual(self.L.slots[jid]["state"], "running")
        self.assertIn("Use blue.", self.builders()[2].stdin)

    def waiting_for_room(self):
        """A review Builder exited rc 0 while another job's Builder takes the only build slot: its slot is `resume`."""
        self.L = self.make(max_builds=2, hold_dead=60)
        jid = self.approved()
        other = self.approved(repo="me/other")
        busy = FakeHandle(ticks=10 ** 6, pid=903)
        self.launcher.add(FakeHandle(ticks=200, rc=0, pid=902), busy, FakeHandle(ticks=10 ** 6, pid=904))
        self.run_for(100)
        self.assertEqual(sorted(j for j, s in self.L.slots.items() if s["state"] == "running"), sorted([jid, other]))
        self.L.max_builds = 1
        self.hub.report(jid, "PR open", state="review", pr_url=URL)
        self.gh.views[URL] = {"state": "OPEN", "headRefName": "ops/%s" % jid, "headRefOid": HEAD,
                              "baseRefName": "main", "isCrossRepository": False, "mergeable": "MERGEABLE",
                              "statusCheckRollup": GREEN}
        self.run_for(300)
        self.assertEqual(self.L.slots[jid]["state"], "resume")
        self.hub.complete(other, "done", pr_url="https://github.com/me/other/pull/1")
        return jid, busy

    def test_no_build_room_waits_in_resume_then_resumes(self):
        jid, busy = self.waiting_for_room()
        self.assertEqual(len(self.builders()), 2)
        self.assertNotIn(("complete", jid, "failed"), self.hub.calls)
        self.assertFalse(self.L._parked(self.w.view(self.w.jobs[jid])))
        busy.kill()
        self.run_for(60)
        b = self.builders()
        self.assertEqual(len(b), 3)
        self.assertEqual(b[2].argv[b[2].argv.index("--resume") + 1], b[0].argv[b[0].argv.index("--session-id") + 1])
        self.assertEqual(self.L.slots[jid]["state"], "running")


class RobustTest(WatchCase):
    def test_AC_2_7_gh_failing_writes_nothing(self):
        jid = self.review_job(RED)
        self.gh.fail = True
        self.run_for(600)
        self.assertEqual([f for f in self.w.flags if f["job_id"] == jid], [])

    def test_AC_2_7_junk_from_gh_writes_nothing(self):
        jid = self.review_job(RED)
        for raw in ("not json", "[]", '{"state": "OPEN"}', "null"):
            self.gh.raw = raw
            self.run_for(200)
        self.assertEqual([f for f in self.w.flags if f["job_id"] == jid], [])
        self.assertEqual(self.gh.writes(), [])

    def test_AC_2_7_gh_raising_does_not_break_tick(self):
        jid = self.review_job(RED)

        def boom(repo, argv):
            raise RuntimeError("gh exploded")
        self.L = self.make(gh=boom)
        self.run_for(600)
        self.assertEqual(self.flags(jid, "devops"), [])


if __name__ == "__main__":
    unittest.main()
