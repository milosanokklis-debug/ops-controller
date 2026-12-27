"""The listener and a job with after-merge items (hub v3.101): the merge does not end it, the update pass is queued once,
its parked Builder comes back to prove the open items, and the proven job is completed. Fake gh, in-memory hub."""
import json
import os

from opsctl.hub import HubError
from opsctl.listen.common import AUTO_RESUMES, HOLD_MAX, MERGE_HOLD_MAX
from opsctl.updater import merge_queue
from opsctl.watchdog import verdict
from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, URL
from tests.test_merge import URL2, MergeCase


class AfterMergeCase(MergeCase):
    def job(self, ticks=20, rc=1, **kw):
        jid = self.review_job(GREEN, builder_ticks=ticks, rc=rc, **kw)
        self.w.jobs[jid]["after_merge"] = ["3", "done:2"]
        return jid

    def prove(self, jid, *steps):
        for step in steps:
            self.hub.add_proof(jid, {"step": step, "kind": "command", "exit_code": 0})

    def count(self, name):
        return len([c for c in self.hub.calls if c[0] == name])

    def builders(self):
        return [c for c, e in self.launcher.launched if c.argv[c.argv.index("--agent") + 1] == "ops-builder"]

    def stays(self, jid, queued=True):
        self.assertEqual(self.state(jid), "review")
        self.assertIn(jid, self.L.slots)
        self.assertEqual(self.flags(jid, "devops"), [])
        self.assertEqual([e["job_id"] for e in self.queue()], [jid] if queued else [])

    def pass_ran(self, jid):
        """The update pass that deployed the merge ended."""
        self.assertEqual([e["job_id"] for e in self.queue()], [jid])
        merge_queue(self.sd, remove=[jid])
        self.sc.active = False


class MergedTest(AfterMergeCase):
    def test_f25e64b8_a_merged_job_with_an_open_item_is_not_completed(self):
        jid = self.job(ticks=10 ** 6)
        self.merge()
        self.w.webhook_merged(URL)
        self.run_for(900)
        self.stays(jid)
        self.assertEqual(self.count("complete"), 0)
        self.assertEqual(len(self.builders()), 1)

    def test_f25e64b8_the_proofs_are_read_only_when_the_job_changes(self):
        jid = self.job(ticks=10 ** 6)
        self.merge()
        self.run_for(300)
        n = self.count("proofs")
        self.run_for(900)
        self.assertEqual(self.count("proofs"), n)
        self.stays(jid)

    def test_f25e64b8_a_proven_job_is_completed_without_a_second_update_pass(self):
        jid = self.job(ticks=10 ** 6)
        self.merge()
        self.run_for(300)
        self.stays(jid)
        entry = self.queue()
        self.prove(jid, "3")
        self.run_for(120)
        self.stays(jid)
        from opsctl.updater import merge_queue
        merge_queue(self.sd, remove=[jid])  # the pass ran
        self.L = self.make(systemctl=self.sc, device="me@pc")  # and restarted the listener
        self.run_for(300)
        self.assertEqual((self.state(jid), self.queue()), ("review", []), entry)
        self.prove(jid, "done:2")
        self.run_for(180)
        self.assertEqual(self.state(jid), "done")
        self.assertEqual(self.queue(), [])

    def ran_and_restarted(self, jid):
        from opsctl.updater import merge_queue
        self.merge()
        self.run_for(300)
        merge_queue(self.sd, remove=[jid])
        self.L = self.make(systemctl=self.sc, device="me@pc")
        self.run_for(5)
        self.assertEqual(self.queue(), [])

    def test_f25e64b8_every_later_sign_of_the_same_merge_queues_no_second_pass(self):
        jid = self.job(ticks=10 ** 6)
        self.ran_and_restarted(jid)
        for _ in range(2):  # the lost lease and the exited Builder both report the done job
            self.L._queue_merge(jid, self.hub.job(jid), self.w.now)
        self.assertEqual(self.queue(), [])

    def test_f25e64b8_a_retried_job_with_a_new_pr_queues_its_own_pass(self):
        jid = self.job(ticks=10 ** 6)
        self.ran_and_restarted(jid)
        self.w.jobs[jid].update(pr_url=URL.replace("80", "81"), pr_urls=None)
        self.L._queue_merge(jid, self.hub.job(jid), self.w.now)
        self.assertEqual([e["job_id"] for e in self.queue()], [jid])

    def test_f25e64b8_a_merged_plan_job_is_not_noted_as_merged_again(self):
        jid = self.job(rc=1)
        self.w.jobs[jid]["drive"] = "plan"
        self.merge()
        self.launcher.add(*[FakeHandle(ticks=5, rc=1, pid=910 + i) for i in range(6)])
        self.run_for(1800)
        notes = [p["text"] for p in self.w.progress if p["job_id"] == jid and "merged by the listener" in p["text"]]
        self.assertEqual(notes, [])
        self.assertEqual(self.state(jid), "review")

    def test_f25e64b8_a_merged_job_nobody_holds_asks_devops_for_the_open_items(self):
        jid = self.job(rc=1)
        self.run_for(60)
        self.L.slots.pop(jid)
        self.w.jobs[jid].update(holder=None, lease_expires_at=None)
        self.merge()
        self.run_for(300)
        flags = self.flags(jid, "devops")
        self.assertEqual(len(flags), 1)
        self.assertIn("3, done:2", flags[0]["reason"])
        self.assertNotIn("not settled", flags[0]["reason"])

    def test_f25e64b8_nobody_is_asked_about_an_unheld_job_while_its_open_items_are_not_known(self):
        jid = self.job(rc=1)
        self.run_for(60)
        self.L.slots.pop(jid)
        self.w.jobs[jid].update(holder=None, lease_expires_at=None)
        self.w.proof_routes = False
        self.merge()
        self.run_for(300)
        self.assertEqual((self.flags(jid, "devops"), self.flags(jid, "helpmee")), ([], []))
        self.w.proof_routes = True
        self.run_for(660)
        self.assertIn("3, done:2", self.flags(jid, "devops")[0]["reason"])

    def unheld(self, **view):
        jid = self.job(rc=1)
        self.run_for(60)
        self.L.slots.pop(jid)
        self.w.jobs[jid].update(holder=None, lease_expires_at=None)
        self.merge()
        self.gh.views[URL].update(view)
        return jid

    def test_f25e64b8_a_short_gh_failure_flags_no_merged_pr_as_not_settled(self):
        jid = self.unheld()
        self.gh.fail = True
        self.run_for(300)
        self.assertEqual(self.flags(jid, "devops"), [])
        self.gh.fail = False
        self.run_for(300)
        self.assertEqual(len(self.flags(jid, "devops")), 1)
        self.assertIn("3, done:2", self.flags(jid, "devops")[0]["reason"])

    def test_f25e64b8_a_pr_gh_never_reads_is_still_flagged(self):
        jid = self.unheld()
        self.gh.fail = True
        self.run_for(1200)
        flags = self.flags(jid, "devops")
        self.assertEqual(len(flags), 1)
        self.assertIn("a PR is not readable with gh", flags[0]["reason"])
        self.assertIn(URL, flags[0]["reason"])

    def test_f25e64b8_an_unheld_job_merged_from_another_branch_names_its_open_items(self):
        jid = self.unheld(headRefName="feature/other")
        self.run_for(300)
        self.assertIn("3, done:2", self.flags(jid, "devops")[0]["reason"])

    def proven_by_devops(self):
        jid = self.unheld()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=940))
        self.run_for(120)
        self.assertEqual(len(self.flags(jid, "devops")), 1)
        self.prove(jid, "3", "done:2")
        self.devops_done(jid)
        return jid

    def test_f25e64b8_an_unheld_job_is_completed_once_devops_proved_its_items(self):
        jid = self.proven_by_devops()
        self.run_for(1200)
        self.assertEqual(self.state(jid), "done")
        self.assertEqual(len(self.flags(jid, "devops")), 1)

    def once(self, name, answer):
        """The hub's or listener's next call of `name` gets `answer` (an exception is raised); later ones are real."""
        owner = self.hub if hasattr(self.hub, name) else self.L
        real, left = getattr(owner, name), [answer]

        def call(*a, **kw):
            if not left:
                return real(*a, **kw)
            if isinstance(left[0], Exception):
                raise left.pop()
            return left.pop()
        setattr(owner, name, call)
        return left

    def ends_without_a_second_flag(self, jid, left):
        self.run_for(1800)
        self.assertEqual((left, self.state(jid), len(self.flags(jid, "devops"))), ([], "done", 1))

    def test_f25e64b8_one_hub_error_on_done_flags_nobody(self):
        jid = self.proven_by_devops()
        self.ends_without_a_second_flag(jid, self.once("complete", HubError("boom", 500)))

    def test_f25e64b8_a_queued_done_that_never_lands_is_tried_again(self):
        jid = self.proven_by_devops()
        self.ends_without_a_second_flag(jid, self.once("complete", None))

    def test_f25e64b8_one_hub_error_on_the_settled_pr_flags_nobody(self):
        jid = self.proven_by_devops()
        self.hub.complete = lambda *a, **kw: self.refuse()
        self.ends_without_a_second_flag(jid, self.once("settle_pr", HubError("boom", 500)))

    def test_f25e64b8_one_failed_pr_list_flags_nobody(self):
        jid = self.proven_by_devops()
        self.w.multi_repo = True
        self.w.jobs[jid].update(related_repos=["me/lib"], pr_urls=[URL, URL2])
        self.gh.views[URL2] = dict(self.gh.views[URL])
        self.ends_without_a_second_flag(jid, self.once("_listed_prs", None))

    def test_f25e64b8_a_proven_unheld_job_the_hub_still_refuses_is_flagged(self):
        jid = self.proven_by_devops()
        self.hub.complete = self.hub.settle_pr = lambda *a, **kw: self.refuse()
        self.run_for(2400)
        self.assertIn("not settled", self.flags(jid, "devops")[1]["reason"])
        self.assertLessEqual(self.refusals, 40)

    refusals = 0

    def refuse(self):
        self.refusals += 1
        raise HubError("refused", 409)

    def test_f25e64b8_two_gh_failures_with_a_flag_between_are_not_one_long_failure(self):
        jid = self.unheld()
        self.gh.fail = True
        self.run_for(60)
        self.hub.set_flag(jid, "helpmee", "which prod host?")
        self.gh.fail = False
        self.run_for(1200)
        self.gh.fail = True
        self.w._clear_flag(jid, "helpmee", "person:owner")
        self.run_for(1080)
        self.assertEqual(self.flags(jid, "devops"), [])

    def test_f25e64b8_an_unheld_job_of_two_repos_names_its_open_items(self):
        jid = self.unheld()
        self.w.multi_repo = True
        self.w.jobs[jid].update(related_repos=["me/lib"], pr_urls=[URL, URL2])
        self.gh.views[URL2] = dict(self.gh.views[URL])
        self.run_for(300)
        self.assertIn("3, done:2", self.flags(jid, "devops")[0]["reason"])

    def test_f25e64b8_an_unheld_job_with_an_open_pr_is_flagged_for_the_pr(self):
        jid = self.unheld(state="OPEN", mergedAt=None)
        self.run_for(300)
        self.assertIn("a PR is still not settled", self.flags(jid, "devops")[0]["reason"])

    def test_f25e64b8_items_proven_before_the_listener_looks_end_the_job_as_before(self):
        jid = self.job()
        self.prove(jid, "3", "done:2")
        self.merge()
        self.run_for(120)
        self.assertEqual(self.state(jid), "done")
        self.assertEqual([e["job_id"] for e in self.queue()], [jid])

    def test_f25e64b8_unreadable_proofs_change_nothing(self):
        jid = self.job(rc=1)
        self.w.proof_routes = False
        self.merge()
        self.run_for(300)
        self.assertEqual((self.state(jid), self.count("complete"), len(self.builders())), ("review", 0, 1))
        self.assertEqual([f for f in self.w.flags if f["job_id"] == jid], [])

    def test_f25e64b8_a_failed_proof_read_is_tried_again_soon(self):
        jid = self.job(ticks=10 ** 6)
        self.prove(jid, "3", "done:2")
        self.w.proof_routes = False
        self.merge()
        self.run_for(300)
        self.assertEqual(self.state(jid), "review")
        self.w.proof_routes = True
        self.run_for(300)
        self.assertEqual(self.state(jid), "done")

    def busy(self, jid, minutes):
        for _ in range(minutes):
            self.hub.progress(jid, "still deploying")
            self.run_for(60)

    def test_f25e64b8_a_job_that_keeps_changing_has_its_proofs_read_at_most_ten_times_an_hour(self):
        jid = self.job(ticks=10 ** 6)
        self.merge()
        self.busy(jid, 60)
        self.assertIn(self.count("proofs"), range(5, 11))
        self.busy(jid, 60)
        self.assertLessEqual(self.count("proofs"), 17)
        self.stays(jid)

    def test_f25e64b8_failing_proof_reads_are_at_most_ten_an_hour(self):
        jid = self.job(ticks=10 ** 6)
        self.w.proof_routes = False
        self.merge()
        self.run_for(3600)
        self.assertIn(self.count("proofs"), range(5, 11))
        self.assertEqual(self.state(jid), "review")

    def test_f25e64b8_a_busy_job_is_completed_within_ten_minutes_of_its_last_proof(self):
        jid = self.job(ticks=10 ** 6)
        self.merge()
        self.busy(jid, 40)
        self.prove(jid, "3", "done:2")
        self.busy(jid, 12)
        self.assertEqual(self.state(jid), "done")

    def test_f25e64b8_a_builder_exit_reads_the_new_proofs_at_once(self):
        jid = self.job(ticks=10 ** 6, rc=0)
        self.merge()
        self.busy(jid, 40)
        read = self.count("proofs")
        self.busy(jid, 1)
        while self.count("proofs") == read:
            self.busy(jid, 1)
        self.prove(jid, "3", "done:2")
        self.L.handles[jid].ticks = 0
        self.run_for(90)
        self.assertEqual((self.state(jid), len(self.builders())), ("done", 1))

    def test_f25e64b8_a_builder_that_exits_while_building_does_not_end_the_job(self):
        jid = self.job(ticks=20, rc=0)
        self.w.jobs[jid].update(state="building", lease_expires_at=self.w.now + 900)
        self.merge()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=901))
        self.run_for(300)
        self.assertEqual((self.state(jid), self.count("complete")), ("building", 0))
        self.pass_ran(jid)
        self.run_for(90)
        self.assertEqual((self.state(jid), self.count("complete")), ("building", 0))
        self.assertIn("3, done:2", self.builders()[1].stdin)


class ResumeTest(AfterMergeCase):
    def test_f25e64b8_a_parked_builder_is_resumed_with_the_open_items(self):
        jid = self.job(rc=1)
        self.run_for(120)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.prove(jid, "3")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=901))
        self.merge()
        self.run_for(300)
        self.pass_ran(jid)
        self.run_for(300)
        self.assertEqual(len(self.builders()), 2)
        said = self.builders()[1].stdin
        self.assertIn("done:2", said)
        self.assertIn("opsctl job done", said)
        self.assertNotIn("3, done:2", said)
        self.assertEqual(self.L.slots[jid]["state"], "running")
        self.stays(jid, queued=False)

    def test_f25e64b8_a_builder_that_never_proves_them_is_stalled_at_the_cap(self):
        jid = self.job(rc=0)
        self.merge()
        self.launcher.add(*[FakeHandle(ticks=30, rc=i % 2, pid=910 + i) for i in range(6)])
        self.run_for(300)
        self.pass_ran(jid)
        self.run_for(1200)
        self.assertEqual(len(self.builders()), 1 + AUTO_RESUMES)
        stalled = self.flags(jid, "stalled")
        self.assertEqual(len(stalled), 1)
        self.assertIn("done:2", stalled[0]["reason"])
        self.stays(jid, queued=False)

    def test_f25e64b8_a_cleared_stall_asks_the_owner_once(self):
        jid = self.job(rc=1)
        self.merge()
        self.launcher.add(*[FakeHandle(ticks=5, rc=1, pid=910 + i) for i in range(6)])
        self.run_for(300)
        self.pass_ran(jid)
        for _ in range(60):
            if self.flags(jid, "stalled"):
                break
            self.run_for(10)
        self.hub.clear_flag(jid, "stalled")
        self.assertEqual(self.flags(jid, "helpmee"), [])
        self.run_for(600)
        self.assertEqual(len(self.flags(jid, "stalled")), 1)
        self.assertEqual(len(self.builders()), 1 + AUTO_RESUMES)
        asked = self.flags(jid, "helpmee")
        self.assertEqual(len(asked), 1)
        self.assertIn("3, done:2", asked[0]["reason"])
        self.launcher.handles[:] = [FakeHandle(ticks=10 ** 6, pid=950)]
        self.w._clear_flag(jid, "helpmee", "person:owner")
        self.run_for(300)
        self.assertEqual(len(self.builders()), 2 + AUTO_RESUMES)

    def test_f25e64b8_the_owner_is_not_asked_while_the_open_items_cannot_be_read(self):
        jid = self.job(rc=1)
        self.w.proof_routes = False
        self.merge()
        self.run_for(60)
        self.pass_ran(jid)
        self.L.slots[jid].update(state="dead", auto_resumes=AUTO_RESUMES + 1)
        self.L.slots[jid].pop("merge_held", None)
        self.run_for(600)
        self.assertEqual(self.flags(jid, "helpmee"), [])
        self.w.proof_routes = True
        self.run_for(660)
        asked = self.flags(jid, "helpmee")
        self.assertEqual(len(asked), 1)
        self.assertIn("3, done:2", asked[0]["reason"])

    def test_f25e64b8_a_queued_resume_waits_while_the_open_items_are_not_known(self):
        jid = self.job(ticks=10 ** 6)
        self.merge()
        self.run_for(300)
        self.pass_ran(jid)
        self.L.slots[jid].update(state="resume", auto_resumes=1)
        self.hub.progress(jid, "still deploying")
        self.L.after_merge_wait[jid] = (self.w.now + 240, 240)
        self.L.after_renew(jid, self.hub.job(jid), self.w.now)
        self.assertEqual((self.L.slots[jid]["state"], len(self.builders())), ("resume", 1))
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=901))
        self.L.after_renew(jid, self.hub.job(jid), self.w.now + 240)
        self.assertEqual((self.L.slots[jid]["state"], len(self.builders())), ("running", 2))

    def test_f25e64b8_a_refused_done_is_no_devops_flag_while_the_open_items_are_not_known(self):
        jid = self.job(rc=1)
        self.run_for(60)
        self.L._after_merge_open(jid, self.hub.job(jid), self.w.now)
        self.hub.progress(jid, "still deploying")
        self.L._done_refused(jid, self.hub.job(jid), [URL], [], "merged: %s" % URL, self.w.now)
        self.assertEqual(self.flags(jid, "devops"), [])

    def test_f25e64b8_an_open_question_or_flag_holds_the_resume(self):
        jid = self.job(rc=1)
        self.run_for(60)
        self.hub.set_flag(jid, "helpmee", "which prod host?")
        self.merge()
        self.run_for(300)
        self.assertEqual(len(self.builders()), 1)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=901))
        self.pass_ran(jid)
        self.w._clear_flag(jid, "helpmee", "person:owner")
        self.run_for(300)
        self.assertEqual(len(self.builders()), 2)
        self.assertIn("3, done:2", self.builders()[1].stdin)


class CloseUnmetTest(AfterMergeCase):
    """Job 438a609b: the owner ends the merged job with its items not met (hub v3.106)."""

    def close_unmet(self, jid):
        self.assertEqual(self.w.open_prs(self.w.jobs[jid]), [], "the hub refuses while a PR reads as open")
        self.w.jobs[jid].update(state="done", holder=None, lease_expires_at=None, not_met={"items": ["3", "done:2"]})

    def test_438a609b_a_merge_without_a_webhook_is_settled_once_on_the_hub(self):
        jid = self.job(ticks=10 ** 6)
        self.merge()
        self.run_for(900)
        self.assertEqual(self.w.open_prs(self.w.jobs[jid]), [])
        self.assertEqual(self.count("settle_pr"), 1)
        self.stays(jid)

    def test_438a609b_a_failed_settle_is_tried_again(self):
        jid = self.job(ticks=10 ** 6)
        real, fails = self.hub.settle_pr, [HubError("boom", 500)]
        self.hub.settle_pr = lambda *a, **kw: self.fail_once(fails) or real(*a, **kw)
        self.merge()
        self.run_for(300)
        self.assertEqual((fails, self.w.open_prs(self.w.jobs[jid])), ([], []))

    def test_438a609b_a_refused_settle_is_not_asked_again(self):
        self.job(ticks=10 ** 6)
        calls = []

        def refuse(*a, **kw):
            calls.append(a)
            raise HubError("not_found", 404)
        self.hub.settle_pr = refuse
        self.merge()
        self.run_for(900)
        self.assertEqual(len(calls), 1)

    def test_438a609b_a_failing_settle_costs_at_most_29_calls_a_day_per_pr(self):
        for status in (None, 401, 500):
            with self.subTest(status):
                self.setUp()
                jid = self.job(ticks=10 ** 6)
                calls = []

                def fail(*a, **kw):
                    calls.append(self.w.now)
                    raise HubError("boom", status)
                self.hub.settle_pr = fail
                self.merge()
                for t in range(int(self.w.now), int(self.w.now) + 24 * 3600, 60):
                    self.w.tick(t)
                    self.L.tick(t)
                self.assertIn(len(calls), range(20, 30))
                self.stays(jid)

    def test_438a609b_only_the_pr_that_failed_is_settled_again(self):
        jid = self.job(ticks=10 ** 6)
        self.w.multi_repo = True
        self.w.jobs[jid].update(related_repos=["me/lib"], pr_urls=[URL, URL2])
        self.gh.views[URL2] = dict(self.gh.views[URL])
        calls, fails = [], [HubError("boom", 500)]

        def settle(_, pr, state, reason=None):
            calls.append(pr)
            if pr == URL2:
                self.fail_once(fails)
        self.hub.settle_pr = settle
        self.merge()
        self.merge(URL2)
        self.run_for(900)
        self.assertEqual(sorted(calls), sorted([URL, URL2, URL2]))

    def fail_once(self, fails):
        if fails:
            raise fails.pop()

    def ended_quietly(self, jid, builders):
        launched, flags = len(self.launcher.launched), len(self.w.flags)
        self.run_for(1800)
        self.assertNotIn(jid, self.L.slots)
        self.assertEqual((self.state(jid), len(self.builders())), ("done", builders))
        self.assertEqual((len(self.launcher.launched), len(self.w.flags)), (launched, flags))

    def parked(self):
        jid = self.job(rc=1)
        self.w.jobs[jid]["after_merge"] = []
        self.run_for(60)
        self.hub.set_flag(jid, "helpmee", "which prod host?")
        self.w.jobs[jid]["after_merge"] = ["3", "done:2"]
        self.merge()
        self.run_for(120)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        return jid

    def test_438a609b_the_slot_of_a_parked_builder_goes_without_a_resume_or_flag(self):
        jid = self.parked()
        self.close_unmet(jid)
        self.ended_quietly(jid, 1)

    def test_438a609b_the_slot_of_a_builder_held_for_the_update_pass_goes_too(self):
        jid = self.job(rc=0)
        self.merge()
        self.run_for(120)
        self.assertEqual(self.L.slots[jid]["state"], "resume")
        self.close_unmet(jid)
        self.pass_ran(jid)
        self.ended_quietly(jid, 1)

    def test_438a609b_a_running_builder_ends_without_a_resume_or_flag(self):
        jid = self.job(ticks=10 ** 6)
        self.merge()
        self.run_for(120)
        handle = self.L.handles[jid]
        self.close_unmet(jid)
        self.ended_quietly(jid, 1)
        self.assertIsNotNone(handle.poll())

    def test_438a609b_a_stalled_flag_left_on_the_ended_job_starts_no_devops(self):
        jid = self.parked()
        self.hub.set_flag(jid, "stalled", "no progress")
        self.close_unmet(jid)
        self.ended_quietly(jid, 1)

    def test_438a609b_a_helpmee_the_ended_job_moved_past_is_cleared(self):
        self.w.stale_helpmee = True
        jid = self.parked()
        self.hub.progress(jid, "the owner answered in the console")
        self.close_unmet(jid)
        self.ended_quietly(jid, 1)
        self.assertIsNotNone(self.flags(jid, "helpmee")[0]["cleared_at"])


class HoldTest(AfterMergeCase):
    """Job 880184bb: no after-merge resume while the merge waits for the update pass that deploys it."""

    def held(self, jid, resumes=None):
        self.assertEqual((len(self.builders()), self.L.slots[jid]["state"]), (1, "resume"))
        self.assertEqual(self.L.slots[jid].get("auto_resumes"), resumes)
        self.assertEqual([k for k in ("stalled", "helpmee", "devops") if any(
            f.get("cleared_at") is None for f in self.flags(jid, k))], [])
        self.assertIn(self.state(jid), ("review", "building"))
        self.assertIsNone(verdict(self.hub.job(jid), self.L.slots[jid], {}, self.w.now, lambda path: self.w.now))
        self.assertEqual([e["job_id"] for e in self.queue()], [jid])

    def released(self, jid):
        self.assertEqual(len(self.builders()), 2)
        self.assertIn("3, done:2", self.builders()[-1].stdin)
        self.assertEqual(self.L.slots[jid]["state"], "running")

    def parked(self):
        jid = self.job(rc=1)
        self.run_for(120)
        self.merge()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=901))
        return jid

    def test_880184bb_a_parked_builder_waits_for_the_update_pass(self):
        jid = self.parked()
        self.run_for(1000)
        self.held(jid)
        self.pass_ran(jid)
        self.run_for(90)
        self.released(jid)
        self.assertEqual(self.L.slots[jid]["auto_resumes"], 1)

    def exits_after_the_merge(self, state):
        jid = self.job(ticks=20, rc=0)
        if state == "building":
            self.w.jobs[jid].update(state="building", lease_expires_at=self.w.now + 900)
        self.merge()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=901))
        self.run_for(1000)
        return jid

    def test_880184bb_a_builder_that_exits_after_the_merge_waits_too(self):
        for state in ("review", "building"):
            with self.subTest(state):
                self.setUp()
                jid = self.exits_after_the_merge(state)
                self.held(jid)
                self.assertEqual((self.state(jid), self.queue()[0]["merged_at"]), (state, "2026-11-29T10:00:00Z"))
                self.pass_ran(jid)
                self.run_for(90)
                self.released(jid)
                self.assertEqual(self.L.slots[jid]["auto_resumes"], 1)

    def test_880184bb_an_exit_right_after_the_merge_is_held_before_the_merge_check_sees_it(self):
        jid = self.job(ticks=10 ** 6, rc=0)
        self.run_for(90)
        self.merge()
        self.L._read_pr(jid, URL, self.w.now)
        self.L.pr_seen[URL] = (self.w.now, dict(self.L.pr_seen[URL][1], open=True, merged=False))
        self.L.merge_next[jid] = self.w.now + 600
        self.L.handles[jid].ticks = 0
        self.run_for(30)
        self.held(jid)

    def test_880184bb_a_flag_cleared_during_the_hold_waits_for_the_pass(self):
        for state in ("review", "building"):
            with self.subTest(state):
                self.setUp()
                jid = self.job(ticks=10 ** 6, rc=1)
                if state == "building":
                    self.w.jobs[jid].update(state="building", lease_expires_at=self.w.now + 900)
                self.run_for(30)
                self.hub.set_flag(jid, "devops", "the deploy is missing")
                self.merge()
                devops = FakeHandle(ticks=10 ** 6, pid=940)
                self.launcher.add(devops, FakeHandle(ticks=10 ** 6, pid=901))
                self.L.handles[jid].ticks = 0
                self.run_for(120)
                self.w._clear_flag(jid, "devops", "person:owner")
                devops.kill()
                self.run_for(600)
                self.held(jid, resumes=0)
                self.pass_ran(jid)
                self.run_for(120)
                self.released(jid)

    def test_880184bb_a_restarted_listener_still_holds(self):
        for state in ("review", "building"):
            with self.subTest(state):
                self.setUp()
                jid = self.exits_after_the_merge(state)
                self.L = self.make(systemctl=self.sc, device="me@pc")
                self.run_for(150)
                self.held(jid)
                self.pass_ran(jid)
                self.run_for(90)
                self.released(jid)

    def test_880184bb_a_pass_that_never_runs_holds_for_twenty_minutes_at_most(self):
        jid = self.parked()
        self.run_for(60)
        queued = self.queue()[0]["queued_at"]
        self.L._start_update = lambda why: None
        self.run_for(int(queued + MERGE_HOLD_MAX - self.w.now) - 5)
        self.held(jid)
        self.run_for(90)
        self.released(jid)
        self.assertEqual([e["job_id"] for e in self.queue()], [jid])

    def test_880184bb_a_running_pass_holds_for_three_hours_at_most(self):
        jid = self.parked()
        self.run_for(MERGE_HOLD_MAX + 600)
        self.assertTrue(self.sc.active)
        self.held(jid)
        merge_queue(self.sd, remove=[jid])
        merge_queue(self.sd, add={"job_id": jid, "repos": ["me/app"], "queued_at": self.w.now - HOLD_MAX + 60})
        self.run_for(30)
        self.held(jid)
        self.run_for(90)
        self.released(jid)

    def test_880184bb_without_systemctl_nothing_is_held(self):
        jid = self.job(rc=1)
        self.L.systemctl = None
        self.run_for(60)
        self.merge()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=901))
        self.run_for(120)
        self.released(jid)

    def test_880184bb_a_new_open_pr_is_not_held_by_the_old_merge(self):
        jid = self.exits_after_the_merge("building")
        new = URL.replace("80", "81")
        self.gh.views[new] = dict(self.gh.views[URL], state="OPEN", mergedAt=None)
        self.w.jobs[jid].update(pr_url=new, pr_urls=None)
        self.run_for(90)
        self.assertEqual(len(self.builders()), 2)

    def test_880184bb_items_proven_during_the_hold_end_the_job(self):
        jid = self.parked()
        self.run_for(300)
        self.held(jid)
        self.prove(jid, "3", "done:2")
        self.run_for(300)
        self.assertEqual((self.state(jid), len(self.builders())), ("done", 1))

    def test_880184bb_a_builder_past_the_cap_asks_nobody_during_the_hold(self):
        jid = self.parked()
        self.L.slots[jid]["auto_resumes"] = AUTO_RESUMES + 1
        self.run_for(300)
        self.assertEqual((self.flags(jid, "helpmee"), self.flags(jid, "stalled"), len(self.builders())), ([], [], 1))
        self.pass_ran(jid)
        self.run_for(90)
        self.assertEqual((len(self.flags(jid, "helpmee")), len(self.builders())), (1, 1))

    def test_880184bb_a_held_builder_costs_no_hub_read_of_its_own(self):
        jid = self.parked()
        self.run_for(120)
        self.held(jid)
        reads, real = [], self.L._fresh
        self.L._fresh = lambda j: reads.append(j) or real(j)
        self.run_for(600)
        self.assertEqual(reads, [])
        self.pass_ran(jid)
        self.run_for(90)
        self.released(jid)

    def exits_building(self, recorded=True):
        """A Builder about to exit rc 0 with its job still building and its PR merged, seconds ago."""
        jid = self.job(ticks=20, rc=0)
        self.w.jobs[jid].update(state="building", lease_expires_at=self.w.now + 900)
        self.merge()
        if not recorded:
            self.w.jobs[jid].update(pr_url=None, pr_urls=None)
            self.gh.listed = [dict(self.gh.views[URL], url=URL)]
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=901))
        return jid

    def gh_fails(self, command, *numbers):
        """The given calls (1 = the first) of `gh pr <command>` fail from the Builder's exit on."""
        calls, real = [], self.L.gh

        def gh(repo, argv):
            if argv[:2] == ["pr", command] and not self.L.handles:
                calls.append(argv)
                if len(calls) in numbers:
                    return 1, "HTTP 502"
            return real(repo, argv)
        self.L.gh = gh
        return calls

    def test_880184bb_a_merged_pr_nobody_recorded_is_recorded_and_held(self):
        jid = self.exits_building(recorded=False)
        self.run_for(600)
        self.held(jid)
        self.assertEqual(self.w.jobs[jid]["pr_url"], URL)
        self.pass_ran(jid)
        self.run_for(90)
        self.released(jid)

    def test_880184bb_a_merged_pr_the_hub_failed_to_record_is_still_held(self):
        jid = self.exits_building(recorded=False)
        progress = self.hub.progress

        def refused(job_id, text, **kw):
            if "pr_url" in kw:
                raise HubError("down", 500)
            return progress(job_id, text, **kw)
        self.hub.progress = refused
        self.run_for(600)
        self.held(jid)
        self.assertIsNone(self.w.jobs[jid]["pr_url"])
        self.pass_ran(jid)
        self.run_for(90)
        self.released(jid)

    def test_880184bb_a_failed_pr_list_at_the_exit_is_read_again(self):
        for failing in ((1,), (2,), (1, 2, 3)):
            with self.subTest(failing=failing):
                self.setUp()
                jid = self.exits_building(recorded=False)
                self.gh_fails("list", *failing)
                self.run_for(600)
                self.held(jid)
                self.pass_ran(jid)
                self.run_for(90)
                self.released(jid)

    def test_880184bb_a_failed_pr_view_at_the_exit_is_read_again(self):
        for failing in ((1,), (1, 2, 3)):
            with self.subTest(failing=failing):
                self.setUp()
                jid = self.exits_building()
                self.gh_fails("view", *failing)
                self.run_for(600)
                self.held(jid)
                self.pass_ran(jid)
                self.run_for(90)
                self.released(jid)

    def test_880184bb_a_gh_that_stays_down_holds_the_builder_for_a_limited_time(self):
        jid = self.exits_building()
        calls = self.gh_fails("view", *range(1, 10 ** 4))
        self.run_for(MERGE_HOLD_MAX - 120)
        self.assertEqual((len(self.builders()), self.L.slots[jid]["state"], self.queue()), (1, "resume", []))
        self.assertLessEqual(len(calls), MERGE_HOLD_MAX // 60)
        self.run_for(300)
        self.assertEqual((len(self.builders()), self.L.slots[jid]["state"]), (2, "running"))

    def test_880184bb_a_merge_without_its_gate_queues_no_pass_at_the_exit(self):
        jid = self.exits_building()
        self.w.jobs[jid]["mode"] = "critical"
        self.run_for(300)
        self.assertEqual(self.queue(), [])
        self.assertEqual(len(self.flags(jid, "helpmee")), 1)

    def test_880184bb_a_failed_pr_list_holds_a_review_builder_of_two_repos_too(self):
        for failing in ((1,), (1, 2, 3)):
            with self.subTest(failing=failing):
                self.setUp()
                jid = self.job(ticks=20, rc=0)
                self.w.multi_repo = True
                self.w.jobs[jid].update(related_repos=["me/lib"], pr_urls=[URL, URL2])
                self.merge()
                self.gh.views[URL2] = dict(self.gh.views[URL])
                self.launcher.add(FakeHandle(ticks=10 ** 6, pid=901))
                self.gh_fails("list", *failing)
                self.run_for(600)
                self.held(jid)
                self.pass_ran(jid)
                self.run_for(90)
                self.released(jid)

    def test_880184bb_the_retry_ends_with_the_hold_also_without_build_room(self):
        jid = self.exits_building()
        calls = self.gh_fails("view", *range(1, 10 ** 4))
        self.L._build_room = lambda j=None: False
        self.run_for(MERGE_HOLD_MAX + 60)
        n = len(calls)
        self.run_for(3600)
        self.assertEqual((len(calls), self.L.slots[jid]["state"]), (n, "resume"))

    def test_880184bb_a_park_ends_the_hold(self):
        jid = self.exits_building()
        self.gh_fails("view", *range(1, 10 ** 4))
        self.run_for(300)
        self.assertTrue(self.L._merge_held(jid, self.hub.job(jid), self.w.now))
        os.makedirs(os.path.join(self.sd, "requests"), exist_ok=True)
        with open(os.path.join(self.sd, "requests", "%s.json" % jid), "w") as f:
            json.dump({"kind": "park", "until_job": "j9", "note": "waits for j9"}, f)
        self.L._take_park(jid, self.L.slots[jid], "building", self.w.now)
        self.assertEqual(self.L.slots[jid]["state"], "parked")
        self.assertFalse(self.L._merge_held(jid, self.hub.job(jid), self.w.now))
        self.assertNotIn("merge_held", self.L.slots[jid])

    def test_880184bb_a_review_builder_waits_while_gh_stays_down(self):
        jid = self.job(ticks=20, rc=0)
        self.merge()
        self.gh_fails("view", *range(1, 10 ** 4))
        self.run_for(MERGE_HOLD_MAX - 120)
        self.assertEqual((len(self.builders()), self.L.slots[jid]["state"]), (1, "resume"))
        self.assertIsNone(verdict(self.hub.job(jid), self.L.slots[jid], {}, self.w.now, lambda path: self.w.now))

    def test_880184bb_a_dropped_pr_that_gh_cannot_show_does_not_end_the_hold(self):
        jid = self.exits_building()
        self.w.multi_repo = True
        self.w.jobs[jid].update(related_repos=["me/lib"], pr_urls=[URL, URL2])
        self.gh.views[URL2] = dict(self.gh.views[URL], state="CLOSED", mergedAt=None)
        self.hub.progress(jid, "PR dropped: %s (not needed)" % URL2)
        self.run_for(300)
        self.held(jid)
        del self.gh.views[URL2]
        self.run_for(300)
        self.held(jid)
