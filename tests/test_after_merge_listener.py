"""The listener and a job with after-merge items (hub v3.101): the merge does not end it, the update pass is queued once,
its parked Builder comes back to prove the open items, and the proven job is completed. Fake gh, in-memory hub."""
from opsctl.listen.common import AUTO_RESUMES
from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, URL
from tests.test_merge import MergeCase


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

    def stays(self, jid):
        self.assertEqual(self.state(jid), "review")
        self.assertIn(jid, self.L.slots)
        self.assertEqual(self.flags(jid, "devops"), [])
        self.assertEqual([e["job_id"] for e in self.queue()], [jid])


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

    def test_f25e64b8_the_saved_queue_mark_ends_with_the_job(self):
        jid = self.job(ticks=10 ** 6)
        self.merge()
        self.run_for(300)
        self.assertEqual(self.L.tries.get("merged:%s" % jid), 1)
        self.prove(jid, "3", "done:2")
        self.run_for(180)
        self.assertEqual(self.state(jid), "done")
        self.assertNotIn("merged:%s" % jid, self.L.tries)  # else the merge of a reopened job queues no pass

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

    def test_f25e64b8_a_failed_proof_read_is_tried_again_at_the_next_check(self):
        jid = self.job(ticks=10 ** 6)
        self.prove(jid, "3", "done:2")
        self.w.proof_routes = False
        self.merge()
        self.run_for(300)
        self.assertEqual(self.state(jid), "review")
        self.w.proof_routes = True
        self.run_for(300)
        self.assertEqual(self.state(jid), "done")

    def test_f25e64b8_a_builder_that_exits_while_building_does_not_end_the_job(self):
        jid = self.job(ticks=20, rc=0)
        self.w.jobs[jid].update(state="building", lease_expires_at=self.w.now + 900)
        self.merge()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=901))
        self.run_for(300)
        self.assertEqual((self.state(jid), self.count("complete")), ("building", 0))
        self.assertEqual([e["job_id"] for e in self.queue()], [jid])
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
        self.assertEqual(len(self.builders()), 2)
        said = self.builders()[1].stdin
        self.assertIn("done:2", said)
        self.assertIn("opsctl job done", said)
        self.assertNotIn("3, done:2", said)
        self.assertEqual(self.L.slots[jid]["state"], "running")
        self.stays(jid)

    def test_f25e64b8_a_builder_that_never_proves_them_is_stalled_at_the_cap(self):
        jid = self.job(rc=0)
        self.merge()
        self.launcher.add(*[FakeHandle(ticks=30, rc=i % 2, pid=910 + i) for i in range(6)])
        self.run_for(1200)
        self.assertEqual(len(self.builders()), 1 + AUTO_RESUMES)
        stalled = self.flags(jid, "stalled")
        self.assertEqual(len(stalled), 1)
        self.assertIn("done:2", stalled[0]["reason"])
        self.stays(jid)

    def test_f25e64b8_a_cleared_stall_does_not_set_another(self):
        jid = self.job(rc=1)
        self.merge()
        self.launcher.add(*[FakeHandle(ticks=5, rc=1, pid=910 + i) for i in range(6)])
        for _ in range(60):
            if self.flags(jid, "stalled"):
                break
            self.run_for(10)
        self.hub.clear_flag(jid, "stalled")
        self.assertEqual(self.flags(jid, "helpmee"), [])
        self.run_for(600)
        self.assertEqual(len(self.flags(jid, "stalled")), 1)
        self.assertEqual(len(self.builders()), 1 + AUTO_RESUMES)

    def test_f25e64b8_an_open_question_or_flag_holds_the_resume(self):
        jid = self.job(rc=1)
        self.run_for(60)
        self.hub.set_flag(jid, "helpmee", "which prod host?")
        self.merge()
        self.run_for(300)
        self.assertEqual(len(self.builders()), 1)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=901))
        self.w._clear_flag(jid, "helpmee", "person:owner")
        self.run_for(300)
        self.assertEqual(len(self.builders()), 2)
        self.assertIn("3, done:2", self.builders()[1].stdin)
