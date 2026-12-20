"""A merged job PR: the listener marks the job done itself (any lane) and, once nothing is building, starts one
update pass scoped to the job's repos (docs/update.md "After a merge"). Fake gh, the in-memory hub and a fake
systemctl; no live services."""
import json
import os
import unittest

from opsctl import listener, updater
from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, HEAD, URL, WatchCase
from tests.test_listener import FakeSystemctl
from tests.test_qa_request import QaCase
from tests.test_gate import HEAD as GHEAD, OTHER as GOTHER, PR as GPR
from opsctl import infra, qa, settings

URL2 = "https://github.com/me/lib/pull/5"
START = ["systemctl", "--user", "start", "--no-block", "opsctl-update.service"]


class MergeCase(WatchCase):
    lane = "work"
    qa_passed = (URL, URL2)  # lane work needs QA Kevin: he passed these PRs of every job at HEAD

    def qa_pass(self, jid, pr, head=HEAD):
        self.w.progress.append({"id": self.w._id("p"), "job_id": jid, "at": self.w.now, "actor": "device:d1",
                                "text": "qa: verdict=PASS sha=%s pr=%s" % (head, pr), "issue_url": None,
                                "pr_url": None, "step": None, "of": None, "pr_urls": None})
        self.w.claim_proof(jid, "qa", head)

    def setUp(self):
        super().setUp()
        self.hub = self.w.device("d1", self.lane)
        self.sc = FakeSystemctl()
        self.L = self.make(systemctl=self.sc, device="me@pc")

    def approved(self, lane=None, repo="me/app", **kw):
        jid = super().approved(lane=lane or self.lane, repo=repo, **kw)
        for pr in self.qa_passed:
            self.qa_pass(jid, pr)
        return jid

    def merge(self, pr=URL, at="2026-11-29T10:00:00Z"):
        self.gh.views[pr].update(state="MERGED", mergedAt=at)

    def state(self, jid):
        return self.w.jobs[jid]["state"]

    def queue(self):
        return updater.merge_queue(self.sd)

    def texts(self, jid):
        return [p["text"] for p in self.w.progress if p["job_id"] == jid]


class MarkDoneTest(MergeCase):
    def test_work_lane_review_job_whose_pr_merged_becomes_done(self):
        jid = self.review_job(GREEN)
        self.run_for(120)
        self.assertEqual(self.state(jid), "review")
        self.merge()
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")
        self.assertIn("merged: %s (seen by the listener)" % URL, self.w.jobs[jid]["note"])
        self.assertTrue(any(t.startswith("merged:") for t in self.texts(jid)), self.texts(jid))
        self.assertNotIn(jid, self.L.slots)
        self.assertFalse([p for p, r in self.L.ci.items() if r.get("job_id") == jid])
        self.assertEqual([e["job_id"] for e in self.queue()], [jid])

    def test_a_hub_without_progress_on_done_jobs_still_completes(self):
        self.w.done_progress = False
        jid = self.review_job(GREEN)
        self.merge()
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")
        self.assertNotIn(jid, self.L.slots)
        self.assertEqual(len(self.queue()), 1)

    def test_multi_pr_job_with_only_some_merged_stays_in_review(self):
        self.w.multi_repo = True
        jid = self.review_job(GREEN)
        self.w.jobs[jid]["related_repos"] = ["me/lib"]
        self.hub.progress(jid, "PRs open", pr_urls=[URL, URL2])
        self.gh.views[URL2] = dict(self.gh.views[URL])
        self.merge()
        self.run_for(300)
        self.assertEqual(self.state(jid), "review")
        self.assertIn(jid, self.L.slots)
        self.assertEqual(self.queue(), [])
        self.merge(URL2)
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")

    def test_closed_without_merge_stays_in_review_with_one_note(self):
        jid = self.review_job(GREEN)
        self.gh.views[URL].update(state="CLOSED", mergedAt=None)
        self.run_for(600)
        self.assertEqual(self.state(jid), "review")
        notes = [t for t in self.texts(jid) if "closed without a merge" in t]
        self.assertEqual(len(notes), 1, self.texts(jid))
        L2 = self.make(systemctl=self.sc, device="me@pc")  # a restart does not note it again
        self.run_for(300, L=L2)
        self.assertEqual(len([t for t in self.texts(jid) if "closed without a merge" in t]), 1)

    def test_gh_failure_changes_nothing(self):
        jid = self.review_job(GREEN)
        self.merge()
        self.gh.fail = True
        self.run_for(300)
        self.assertEqual(self.state(jid), "review")
        self.assertIn(jid, self.L.slots)
        self.assertEqual(self.queue(), [])

    def test_fork_or_other_branch_pr_is_never_acted_on(self):
        jid = self.review_job(GREEN)
        self.merge()
        self.gh.views[URL]["isCrossRepository"] = True
        self.run_for(300)
        self.assertEqual(self.state(jid), "review")
        self.gh.views[URL].update(isCrossRepository=False, headRefName="feature")
        self.run_for(300)
        self.assertEqual(self.state(jid), "review")

    def test_a_review_job_with_no_pr_is_never_completed(self):
        jid = self.review_job(GREEN)
        self.w.jobs[jid]["pr_url"] = None
        self.run_for(300)
        self.assertEqual(self.state(jid), "review")

    def test_pr_is_read_once_per_ci_every(self):
        self.review_job(GREEN)
        self.run_for(600)
        self.assertLessEqual(len(self.gh.views_of(URL)), 600 // 60 + 1)

    def test_webhook_done_first_is_quiet_and_queues_one_update(self):
        jid = self.review_job(GREEN)
        self.merge()
        self.w.webhook_merged(URL)
        self.run_for(300)
        self.assertEqual(self.state(jid), "done")
        self.assertNotIn(jid, self.L.slots)
        self.assertEqual([e["job_id"] for e in self.queue()], [jid])
        self.assertEqual(len(self.sc.starts()), 1)

    def test_another_devices_job_is_refused_quietly_and_not_retried_each_poll(self):
        other = self.w.device("d2", self.lane)
        jid = self.approved()
        other.claim_stage("approved")
        other.report(jid, "PR open", state="review", pr_url=URL)
        self.gh.views[URL] = {"state": "MERGED", "mergedAt": "2026-11-29T10:00:00Z", "headRefName": "ops/%s" % jid,
                              "headRefOid": HEAD, "baseRefName": "main", "isCrossRepository": False,
                              "mergeable": "UNKNOWN", "statusCheckRollup": GREEN}
        self.run_for(900)
        self.assertEqual(self.state(jid), "review")
        tries = [c for c in self.hub.calls if c[0] == "complete" and c[1] == jid]
        self.assertGreaterEqual(len(tries), 1)
        self.assertLessEqual(len(tries), 900 // 60 + 1)
        self.assertEqual(self.queue(), [])
        self.assertEqual(self.sc.starts(), [])

    def test_a_queued_complete_is_not_sent_again_and_counts_once_the_hub_shows_done(self):
        jid = self.review_job(GREEN)
        self.w.complete_queued = True
        flush, self.hub.flush = self.hub.flush, lambda: 0  # the hub is down: the outbox keeps it
        self.merge()
        self.run_for(300)
        self.assertEqual(self.state(jid), "review")
        self.assertIn(jid, self.L.slots)
        self.assertEqual(self.queue(), [])
        self.hub.flush = flush
        self.run_for(300)
        self.assertEqual(len([c for c in self.hub.calls if c[0] == "complete"]), 1)
        self.assertEqual(self.state(jid), "done")
        self.assertNotIn(jid, self.L.slots)
        self.assertEqual([e["job_id"] for e in self.queue()], [jid])

    def test_builder_done_itself_queues_the_update(self):
        jid = self.approved()
        h = FakeHandle(ticks=40, rc=0, pid=901)
        self.launcher.add(h)
        self.run_for(10)
        self.hub.report(jid, "PR open", state="review", pr_url=URL)
        self.hub.complete(jid, "done", pr_url=URL)
        self.run_for(120)
        self.assertNotIn(jid, self.L.slots)
        self.assertEqual([e["job_id"] for e in self.queue()], [jid])

    def test_done_between_polls_with_the_lease_lost_still_queues_the_update(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10 ** 6, rc=0, pid=904))
        self.run_for(10)
        self.hub.report(jid, "PR open", state="review", pr_url=URL)
        self.hub.complete(jid, "done", pr_url=URL)
        self.L._renew_all(self.w.now)  # its last poll still said building: renew is refused
        self.assertNotIn(jid, self.L.slots)
        self.assertEqual([e["job_id"] for e in self.queue()], [jid])

    def test_open_pr_ci_fix_path_is_unchanged(self):
        from tests.test_ci_watch import RED
        jid = self.review_job(RED)
        self.run_for(300)
        self.assertEqual(len(self.flags(jid, "devops")), 1)
        self.assertEqual(self.state(jid), "review")


class BuilderExitTest(MergeCase):
    """A Builder that exits rc 0 with the job still building and its branch PR merged finishes the job."""

    def row(self, jid, state="MERGED", url=URL, **kw):
        r = {"url": url, "state": state, "headRefName": "ops/%s" % jid, "isCrossRepository": False,
             "mergedAt": "2026-11-29T10:00:00Z" if state == "MERGED" else None}
        r.update(kw)
        return r

    def exited(self, rows, rc=0):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=5, rc=rc, pid=905))
        self.gh.listed = [r(jid) if callable(r) else r for r in rows]
        self.run_for(60)
        return jid

    def test_rc0_and_a_merged_branch_pr_ends_the_job_done(self):
        jid = self.exited([lambda j: self.row(j, headRefOid=HEAD)])
        self.assertEqual(self.state(jid), "done")
        self.assertEqual(self.w.jobs[jid]["pr_url"], URL)
        self.assertNotIn(jid, self.L.slots)
        self.assertEqual([e["job_id"] for e in self.queue()], [jid])

    def test_branch_prs_ignores_other_branches_and_forks(self):
        jid = self.approved()
        self.gh.listed = [self.row(jid, headRefName="feature"), self.row(jid, isCrossRepository=True),
                          self.row(jid, url="https://github.com/other/x/pull/1"), self.row(jid)]
        job = {"id": jid, "repo": "me/app", "state": "building"}
        self.assertEqual(self.L._branch_prs(jid, job, 0), [(URL, True, "2026-11-29T10:00:00Z", "")])  # AC-5.1: + head

    def test_rc0_with_no_pr_leaves_the_slot_dead(self):
        jid = self.exited([])
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertIn("exited (rc 0) with the job still building", self.L.slots[jid]["why"])
        self.assertEqual(self.state(jid), "building")

    def test_rc0_with_an_open_pr_leaves_the_slot_dead(self):
        jid = self.exited([lambda j: self.row(j, state="OPEN")])
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertEqual(self.state(jid), "building")

    def test_a_nonzero_rc_with_a_merged_pr_leaves_the_slot_dead(self):
        jid = self.exited([lambda j: self.row(j)], rc=1)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertEqual(self.state(jid), "building")

    def test_a_gh_failure_leaves_the_slot_dead(self):
        self.gh.fail = True
        jid = self.exited([])
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertEqual(self.state(jid), "building")

    def test_a_hub_hiccup_on_the_fresh_read_does_not_crash(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=906))
        self.run_for(3)
        self.gh.listed = [self.row(jid, state="OPEN")]
        self.L._fresh = lambda j: False
        self.run_for(60)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.assertEqual(self.state(jid), "building")


class MergeUpdateTest(MergeCase):
    def marker(self):
        return updater.marker_file(self.sd)

    def test_merge_with_nothing_building_starts_the_unit_once(self):
        jid = self.review_job(GREEN)
        self.merge()
        self.run_for(600)
        self.assertEqual(self.sc.starts(), [START])
        with open(self.marker()) as f:
            m = json.load(f)
        self.assertEqual(m["job_id"], jid)
        self.assertEqual(m["repos"], ["me/app"])
        self.sc.active = False  # the pass ended and cleared its entry
        updater.merge_queue(self.sd, remove=[jid])
        os.remove(self.marker())
        self.run_for(600)
        self.assertEqual(self.sc.starts(), [START])

    def test_c1fe0551_a_running_builder_does_not_hold_the_merge_update(self):
        jid = self.review_job(GREEN)
        busy = self.approved(repo="me/other")
        self.launcher.add(FakeHandle(ticks=10 ** 6, rc=0, pid=902))
        self.run_for(60)
        self.assertEqual(self.state(busy), "building")
        self.merge()
        self.run_for(120 + listener.MERGE_SETTLE)
        self.assertEqual(self.state(jid), "done")
        self.assertEqual(self.sc.starts(), [START])
        self.assertEqual(self.state(busy), "building")

    def test_another_job_in_review_does_not_hold_it_back(self):
        jid = self.review_job(GREEN)
        idle = self.approved(repo="me/other")
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=903))
        self.run_for(30)
        self.hub.report(idle, "PR open", state="review", pr_url="https://github.com/me/other/pull/2")
        self.run_for(60)
        self.assertEqual(self.L.slots[idle]["state"], "dead")
        self.merge()
        self.run_for(120 + listener.MERGE_SETTLE)
        self.assertEqual(self.state(jid), "done")
        self.assertEqual(self.sc.starts(), [START])

    def test_a_held_building_job_does_not_hold_it_back(self):
        jid = self.review_job(GREEN)
        held = self.approved(repo="me/other")
        self.run_for(1)
        self.usage.near = True  # keeps the held slot from starting
        self.L.slots[held] = {"job_id": held, "role": "builder", "state": "queued", "queued_at": self.w.now,
                              "repos": ["me/other"], "seen_q": []}
        self.w.jobs[held].update(state="building", holder="d1", lease_expires_at=self.w.now + 600)
        self.merge()
        self.run_for(120 + listener.MERGE_SETTLE)
        self.assertEqual(self.state(jid), "done")
        self.assertEqual(self.state(held), "building")
        self.assertEqual(self.sc.starts(), [START])

    def test_a_pending_command_or_a_running_pass_waits(self):
        jid = self.review_job(GREEN)
        os.makedirs(os.path.join(self.sd, "update"), exist_ok=True)
        with open(updater.pending_file(self.sd), "w") as f:
            json.dump({"command_id": "c1"}, f)
        self.sc.active = True
        self.merge()
        self.run_for(300)
        self.assertEqual(self.state(jid), "done")
        self.assertEqual(self.sc.starts(), [])
        self.sc.active = False
        os.remove(updater.pending_file(self.sd))
        self.run_for(120)
        self.assertEqual(self.sc.starts(), [START])

    def test_a_merge_json_left_from_before_a_restart_is_picked_up(self):
        updater.merge_queue(self.sd, add={"job_id": "j-old", "repos": ["me/app"], "merged_at": "2026-11-28T00:00:00Z"})
        self.run_for(60)
        self.assertEqual(self.sc.starts(), [START])
        with open(self.marker()) as f:
            self.assertEqual(json.load(f)["job_id"], "j-old")

    def queue3(self, at):
        for jid, repos in (("j-1", ["me/app"]), ("j-2", ["me/lib"]), ("j-3", ["me/app", "me/web"])):
            updater.merge_queue(self.sd, add={"job_id": jid, "repos": repos, "merged_at": "x", "queued_at": at})

    def test_merges_within_the_settle_window_start_one_pass_for_all_of_them(self):
        self.queue3(self.w.now)
        self.L._merge_update(self.w.now + 60)
        self.assertEqual(self.sc.starts(), [], "started inside the settle window")
        self.assertTrue(self.L._update_pending(self.w.now + 60), "a settling batch holds new builders")
        self.L._merge_update(self.w.now + listener.MERGE_SETTLE)
        self.assertEqual(self.sc.starts(), [START])
        with open(self.marker()) as f:
            m = json.load(f)
        self.assertEqual(m["job_ids"], ["j-1", "j-2", "j-3"])
        self.assertEqual(m["job_id"], "j-1")
        self.assertEqual(sorted(m["repos"]), ["me/app", "me/lib", "me/web"])
        self.L._merge_update(self.w.now + listener.MERGE_SETTLE + 60)
        self.assertEqual(self.sc.starts(), [START])

    def test_a_running_pass_holds_the_batch(self):
        self.queue3(self.w.now - listener.MERGE_SETTLE)
        self.sc.active = True
        self.L._merge_update(self.w.now)
        self.assertEqual(self.sc.starts(), [])
        self.assertFalse(os.path.exists(self.marker()))

    def test_an_entry_with_no_repos_widens_the_batch_to_every_repo(self):
        self.queue3(self.w.now - listener.MERGE_SETTLE)
        updater.merge_queue(self.sd, add={"job_id": "j-4", "repos": [], "merged_at": "x"})
        self.L._merge_update(self.w.now)
        with open(self.marker()) as f:
            m = json.load(f)
        self.assertEqual(m["job_ids"], ["j-1", "j-2", "j-3", "j-4"])
        self.assertEqual(m["repos"], [])

    def test_a_pass_that_died_is_retried_at_most_hourly(self):
        updater.merge_queue(self.sd, add={"job_id": "j-1", "repos": ["me/app"], "merged_at": "x"})
        self.run_for(60)
        self.sc.active = False  # it ended without clearing its entry
        self.run_for(1200)
        self.assertEqual(len(self.sc.starts()), 1)
        self.run_for(3000)
        self.assertEqual(len(self.sc.starts()), 2)


class MergeQueueTest(unittest.TestCase):
    def test_add_dedupes_by_job_id_and_remove_drops_only_named_ids(self):
        from tests.fakes import tmpdir
        with tmpdir() as d:
            updater.merge_queue(d, add={"job_id": "a", "repos": ["me/app"], "merged_at": "1"})
            updater.merge_queue(d, add={"job_id": "a", "repos": ["me/app"], "merged_at": "2"})
            updater.merge_queue(d, add={"job_id": "b", "repos": ["me/lib"], "merged_at": "3"})
            self.assertEqual([e["job_id"] for e in updater.merge_queue(d)], ["a", "b"])
            updater.merge_queue(d, remove=["a"])
            self.assertEqual([e["job_id"] for e in updater.merge_queue(d)], ["b"])


if __name__ == "__main__":
    unittest.main()


ICAPS = infra.caps(settings.DEFAULTS)
INUMS = {"cost_usd_month": 10, "grafana_queries_day": 100, "grafana_active_series": 500, "grafana_logs_gb_month": 1,
         "grafana_traces_gb_month": 0.5, "storage_mb_month": 20, "latency_ms_p95": 0}
IBASIS = {"cost": "c", "grafana": "g", "storage": "s", "latency": "None expected: l"}
IOWNER = {"by": "person:owner@x", "source": "owner", "at": "2026-12-01T00:00:00Z"}


def iestimate(**n):
    return dict(INUMS, **n, basis=dict(IBASIS), caps=ICAPS, approval=None)


def ireview(pr, sha, approval=None, **n):
    return {"reviewer": "qa-kevin", "sha": sha, "pr": pr, "final": dict(INUMS, **n), "basis": dict(IBASIS),
            "agree": True, "verdict": "PASS", "approval": approval}


class InfraDoneTest(QaCase):
    """Step 6: `opsctl job done` holds a work-lane job with an infra estimate until the infra gate clears."""

    def setUp(self):
        super().setUp()
        self.in_review()
        self.hub.progress(self.jid, qa.verdict_entry("PASS", GPR, GHEAD))
        self.w.claim_proof(self.jid, "qa", GHEAD)
        self.w.jobs[self.jid]["infra_estimate"] = iestimate()

    def done(self):
        return self.run_("builder", "done", "--pr", GPR)

    def held(self, *words):
        rc, out = self.done()
        self.assertEqual(rc, 1, out)
        for w in words:
            self.assertIn(w, out)
        self.assertEqual(self.merges, [])
        return out

    def test_no_infra_review_holds(self):
        self.held("infra review")

    def test_budget_no_or_stale_review_holds_without_reading_the_hub_grafana_sum(self):
        self.held("infra review")
        self.w.jobs[self.jid]["infra_review"] = ireview(GPR, GOTHER)
        self.held("stale")
        self.assertNotIn("grafana_usage", [c[0] for c in self.hub.calls])

    def test_a_stale_infra_review_holds(self):
        self.w.jobs[self.jid]["infra_review"] = ireview(GPR, GOTHER)
        self.held("stale")

    def test_cost_over_25_without_approval_holds_and_merges_once_approved(self):
        self.w.jobs[self.jid]["infra_estimate"] = iestimate(cost_usd_month=30)
        self.w.jobs[self.jid]["infra_review"] = ireview(GPR, GHEAD, cost_usd_month=30)
        self.held("approval")
        self.w.jobs[self.jid]["infra_review"]["approval"] = IOWNER
        rc, out = self.done()
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.merges), 1)

    def test_grafana_over_with_the_other_jobs_holds_whatever_is_approved(self):
        self.w.jobs[self.jid]["infra_review"] = ireview(GPR, GHEAD, approval=IOWNER)
        self.w.create_job("work", "me/b", "B", "x", state="building", infra_estimate=dict(INUMS, grafana_active_series=9600))
        self.held("Grafana", "cannot be approved")

    def test_within_at_the_head_merges(self):
        self.w.jobs[self.jid]["infra_review"] = ireview(GPR, GHEAD)
        rc, out = self.done()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "done")


class InfraListenerTest(MergeCase):
    """Step 6: the listener's PLAN legacy merge runs the same infra check."""

    def test_plan_legacy_merge_waits_for_the_infra_review(self):
        from tests.test_plan_merge import MergeGh
        self.gh = MergeGh()
        self.L = self.make(systemctl=self.sc, device="me@pc")
        jid = self.review_job(GREEN, isDraft=True)
        self.w.jobs[jid].update(drive="plan", infra_estimate=iestimate())
        self.run_for(300)
        self.assertEqual(self.gh.writes(), [])
        self.assertNotEqual(self.state(jid), "done")
        self.w.jobs[jid]["infra_review"] = ireview(URL, HEAD)
        self.run_for(300)
        self.assertEqual(self.state(jid), "done")

    def test_budget_a_proof_hold_reads_the_proofs_at_most_once_an_hour_until_the_job_moves(self):
        from tests.test_plan_merge import MergeGh
        from tests.test_proof_gate import HANDOFF, full
        self.gh = MergeGh()
        self.L = self.make(systemctl=self.sc, device="me@pc")
        jid = self.review_job(GREEN, isDraft=True)
        self.w.jobs[jid].update(drive="plan", handoff=HANDOFF, agent="ops-builder")
        self.run_for(1800)
        self.assertEqual([c[0] for c in self.L.hub.calls].count("proofs"), 1)
        self.assertNotEqual(self.state(jid), "done")
        self.w.proofs += [dict(x, job_id=jid, repo="me/app") for x in full(sha=HEAD)]
        self.w.jobs[jid]["last_activity_at"] = "2099-01-01T00:00:00.000Z"
        self.run_for(300)
        self.assertEqual(self.state(jid), "done")

    def test_budget_an_infra_hold_reads_the_grafana_sum_at_most_once_an_hour(self):
        from tests.test_plan_merge import MergeGh
        self.gh = MergeGh()
        self.L = self.make(systemctl=self.sc, device="me@pc")
        jid = self.review_job(GREEN, isDraft=True)
        self.w.jobs[jid].update(drive="plan", infra_estimate=iestimate(), infra_review=ireview(URL, HEAD))
        self.w.create_job("work", "me/b", "B", "x", state="building", infra_estimate=dict(INUMS, grafana_active_series=9600))
        self.run_for(1800)
        self.assertEqual([c[0] for c in self.L.hub.calls].count("grafana_usage"), 1)
        self.assertNotEqual(self.state(jid), "done")
