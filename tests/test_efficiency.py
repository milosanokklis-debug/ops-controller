"""Job 53337a1c: a job far slower than similar ones, or failing twice the same way, starts its board's project manager
once; the manager files one proposal per cause and the manager of a hub-lane board decides it."""
import io
import unittest

from opsctl import efficiency, pmcli
from opsctl.listen.project_scribe import PROJECT_EVERY
from tests.test_board_pm import ManagedProject, PmCase

SIZE = {"bucket": "30-60", "reason": "two files"}


def row(jid, minutes=20.0, repo="me/app", agent="ops-builder", ci=2, retries=0, usd=1.0, bucket="30-60"):
    return {"id": jid, "repo": repo, "agent": agent, "estimate": bucket and {"bucket": bucket}, "builder_minutes": minutes,
            "ci_runs": ci, "retries": retries, "cost_usd": usd, "waiting_minutes": 3.0, "tokens": 1000}


def similar(n=5, **kw):
    return [row("old-%d" % i, **kw) for i in range(n)]


class CompareTest(unittest.TestCase):
    job = row("j")

    def compare(self, rows, **kw):
        return efficiency.slow(self.job, row("j", **kw), rows)

    def test_the_thresholds(self):
        for minutes, slow in ((50.0, True), (49.0, False), (20.0, False)):
            self.assertEqual(bool(self.compare(similar(), minutes=minutes)), slow, minutes)
        self.assertIsNone(self.compare(similar(minutes=60.0), minutes=119.0), "30 min over the median, not twice the quartile")
        self.assertTrue(self.compare(similar(minutes=60.0), minutes=121.0))
        for field in ("ci", "retries"):
            self.assertIsNone(self.compare(similar(**{field: 0}), **{field: 2}))
            self.assertTrue(self.compare(similar(**{field: 0}), **{field: 3}))

    def test_the_cause_is_the_measure_furthest_over_and_the_excess_is_over_the_median(self):
        s = self.compare(similar(), minutes=55.0, ci=40, usd=3.5)
        self.assertEqual((s["cause"], s["minutes"], s["usd"]), ("slow:me/app:ops-builder:ci", 35.0, 2.5))
        s = self.compare(similar(), minutes=500.0, ci=6, usd=0.5)
        self.assertEqual((s["cause"], s["minutes"], s["usd"]), ("slow:me/app:ops-builder:build", 480.0, 0))
        for number in ("500", "20", "5 "):
            self.assertIn(number, s["evidence"])

    def test_similar_is_the_same_repo_agent_and_size_then_the_same_size(self):
        near, far = similar(4), [row("f%d" % i, minutes=200.0, repo="me/other") for i in range(5)]
        self.assertTrue(self.compare(near + [row("n", minutes=20.0)] + far, minutes=100.0))
        self.assertIsNone(self.compare(near + far, minutes=100.0), "4 of its own: compared with the lane's")
        self.assertIsNone(self.compare(near, minutes=900.0))
        self.assertIsNone(self.compare(similar(9, bucket="2-4h"), minutes=900.0))
        self.assertIsNone(self.compare(near + [row("j")], minutes=900.0), "never with itself")

    def test_unknown_numbers_are_left_out(self):
        self.assertIsNone(self.compare(similar(4) + similar(3, minutes=None), minutes=900.0))
        self.assertIsNone(self.compare(similar(ci=None), ci=50), "jobs from before the count")
        self.assertIsNone(self.compare(similar(), minutes=None, ci=None))
        self.assertEqual(self.compare(similar(usd=None), minutes=900.0)["usd"], 0)
        self.assertIsNone(efficiency.slow(row("j", bucket=None), row("j", minutes=900.0), similar(bucket=None)))

    def usd_line(self, **numbers):
        evidence = efficiency.signal("c", self.job, dict(row("j"), **numbers), similar())["evidence"]
        return [line for line in evidence.splitlines() if "USD" in line]

    def test_the_cost_is_the_hubs_number_and_says_how_many_runs_reported_none(self):
        compared = "; 5 similar jobs: median 1, upper quartile 1"
        self.assertEqual(self.usd_line(cost_usd=1234.5678, runs_without_cost=0), ["1234.5678 USD" + compared])
        self.assertEqual(self.usd_line(cost_usd=3.5, runs_without_cost=2), ["3.5 USD, 2 runs without a cost" + compared])
        self.assertEqual(self.usd_line(cost_usd=3.5, runs_without_cost=1), ["3.5 USD, 1 run without a cost" + compared])
        self.assertEqual(self.usd_line(cost_usd=None, runs_without_cost=2), ["unknown USD, 2 runs without a cost"])

    def test_an_older_hub_sends_no_count_of_runs_without_a_cost(self):
        self.assertEqual(self.usd_line(cost_usd=3.5), ["3.5 USD; 5 similar jobs: median 1, upper quartile 1"])
        self.assertEqual(self.usd_line(cost_usd=None), [])

    def test_the_same_failure_without_ids_numbers_times_and_paths(self):
        a = "npm ERR! at 2026-12-28T10:00:01Z in /home/a/x.ts job 53337a1c-60de-4c70-8689-bb2f916bb1c6: timeout after 30 s"
        b = "npm ERR! at 2026-12-29T23:10:59Z in /srv/b/y.ts job a7b8b8fb-1111-4c70-8689-bb2f916bb1c6: timeout after 45 s"
        self.assertEqual(efficiency.repeat_cause(a), efficiency.repeat_cause(b))
        self.assertRegex(efficiency.repeat_cause(a), r"^repeat:[0-9a-f]{12}$")
        self.assertNotEqual(efficiency.repeat_cause(a), efficiency.repeat_cause("npm ERR! out of memory"))
        for nothing in (None, "", " 404 /tmp/x "):
            self.assertIsNone(efficiency.repeat_cause(nothing))


class Signals:
    """The listener's side, on a standing board and in an AI-managed project."""

    def setUp(self):
        super().setUp()
        self.w.history = similar()
        self.on_board = dict(self.on_board, estimate=SIZE)

    def reads(self):
        return [c[1] for c in self.hub.calls if c[0] == "job_numbers"]

    def runs(self, kind):
        return [c.stdin for c, _ in self.pms() if "\nEvent %s:" % kind in c.stdin]

    def data(self, said):
        return said.split("## Why you were started")[1].split("<<<data:")[1]

    def fails(self, jid, *notes):
        for note in notes:
            self.w.jobs[jid]["note"] = note
            self.w._retry(self.w.jobs[jid], "job.failed")
            self.run_for(40)

    def test_a_slow_running_job_starts_one_run_and_no_second_after_a_restart(self):
        jid = self.building()
        self.w.numbers[jid] = row(jid, minutes=None)
        self.run_for(49 * 60)
        self.assertEqual((self.runs("slow"), self.reads()), ([], [None]), "not read before the threshold")
        self.run_for(3 * 60)
        self.assertEqual(len(self.runs("slow")), 1, self.logs)
        self.assertIn("Event slow:%s: " % jid, self.said())
        self.assertIn("median 20", self.data(self.said()))
        self.end("pm")
        self.run_for(60)
        self.restart_listener()
        self.run_for(PROJECT_EVERY * 2)
        self.assertEqual(len(self.runs("slow")), 1)
        self.assertEqual(self.reads(), [None, jid])
        sig, = self.L.efficiency["signals"].values()
        self.assertEqual((sig["job_id"], sig["cause"]), (jid, "slow:me/app:ops-builder:build"))

    def test_a_job_is_compared_once_when_it_ends(self):
        slow, normal = self.building(), self.building(repo="me/other")
        self.w.numbers = {slow: row(slow, ci=30), normal: row(normal, repo="me/other")}
        for jid in (slow, normal):
            self.w.jobs[jid]["state"] = "done"
        self.run_for(PROJECT_EVERY * 2)
        self.assertEqual(len(self.runs("slow")), 1, self.logs)
        self.assertIn("slow:%s" % slow, self.runs("slow")[0])
        self.assertEqual(sorted(self.reads(), key=str), sorted([None, slow, normal], key=str))

    def test_the_baseline_is_read_once_a_day(self):
        self.building()
        self.run_for(1200)
        self.restart_listener()
        self.run_for(1200)
        self.assertEqual(self.reads(), [None])
        self.run_for(40, start=self.w.now + 86400)
        self.assertEqual(self.reads().count(None), 2)

    def test_too_few_similar_jobs_start_none_and_are_not_read(self):
        self.w.history = similar(4)
        jid = self.building()
        self.run_for(3600)
        self.w.jobs[jid]["state"] = "done"
        self.run_for(PROJECT_EVERY * 2)
        self.assertEqual((self.runs("slow"), self.reads()), ([], [None]))

    def test_the_same_failure_twice_starts_one_run(self):
        jid = self.waiting()
        self.w.numbers[jid] = row(jid, minutes=33.0, usd=2.0)
        self.run_for(40)
        self.fails(jid, "launch of the builder failed: no space left (12 MB)", "launch of the builder failed: no space left (9 MB)")
        self.run_for(60)
        self.assertEqual(len(self.runs("repeat")), 1, self.logs)
        self.assertIn("no space left", self.data(self.runs("repeat")[0]))
        sig, = self.L.efficiency["signals"].values()
        self.assertEqual((sig["cause"].split(":")[0], sig["minutes"], sig["usd"]), ("repeat", 13.0, 1.0))
        self.end("pm")
        self.restart_listener()
        self.run_for(PROJECT_EVERY)
        self.assertEqual(len(self.runs("repeat")), 1)

    def test_an_unchanged_note_is_the_same_failure_only_while_the_lease_ran(self):
        jid = self.waiting()
        self.w.numbers[jid] = row(jid)
        self.run_for(40)
        self.fails(jid, "tests fail")
        self.w.jobs[jid].update(state="awaiting_approval", lease_expires_at=self.w.now + 100)
        self.run_for(200)
        self.assertEqual(self.w.jobs[jid]["attempts"], 2, "the lease ran out and left the old note")
        self.assertEqual(self.runs("repeat"), [])

    def test_two_leases_that_ran_out_are_a_repeat(self):
        jid = self.waiting()
        self.w.numbers[jid] = row(jid)
        for _ in range(2):
            self.w.jobs[jid].update(state="awaiting_approval", lease_expires_at=self.w.now + 100)
            self.run_for(200)
        self.assertEqual(len(self.runs("repeat")), 1, self.logs)

    def test_two_different_failures_start_none(self):
        jid = self.waiting()
        self.run_for(40)
        self.fails(jid, "tests fail", "no space left")
        self.run_for(120)
        self.assertEqual(self.runs("repeat"), [])

    def test_an_old_hub_starts_none_and_logs_once(self):
        for status in (404, 422):
            self.w.efficiency = status
            self.logs.clear()
            self.restart_listener()
            jid = self.building(repo="me/%d" % status)
            self.fails(jid, "tests fail", "tests fail")
            self.run_for(3700)
            self.assertEqual(self.runs("slow") + self.runs("repeat"), [])
            self.assertEqual(len([m for m in self.logs if "v3.114" in m]), 1, self.logs)

    def test_a_hub_error_is_tried_again(self):
        jid = self.waiting()
        self.w.numbers[jid] = row(jid)
        self.run_for(40)
        self.w.efficiency = 503
        self.fails(jid, "tests fail", "tests fail")
        self.assertEqual(self.runs("repeat"), [])
        self.w.efficiency = None
        self.run_for(3700)
        self.assertEqual(len(self.runs("repeat")), 1, self.logs)


class StandingSignals(Signals, PmCase):
    pass


class ManagedSignals(Signals, ManagedProject, PmCase):
    def test_a_section_job_is_compared_too(self):
        jid = self.building(project_role="section")
        self.w.numbers[jid] = row(jid, ci=30)
        self.w.jobs[jid]["state"] = "done"
        self.run_for(PROJECT_EVERY * 2)
        self.assertEqual(len(self.runs("slow")), 1, self.logs)


class Proposals(PmCase):
    """From made-up job data to the hub: file in the personal lane, decide in the hub lane."""

    def pm(self, run, *argv):
        """`opsctl pm <argv>` in the PM run `run` (its env)."""
        out = io.StringIO()
        rc = pmcli.main(list(argv), env=run[1], hub=self.L.hub, out=out, gh=lambda a: (0, "{}"))
        return rc, out.getvalue()

    def slow_job(self, **kw):
        """A done job with these numbers; the PM runs its event started."""
        jid, before = self.building(estimate=SIZE), len(self.pms())
        self.w.numbers[jid] = row(jid, **kw)
        self.w.jobs[jid]["state"] = "done"
        self.end("builder")
        self.run_for(60)
        return jid, self.pms()[before:]

    def propose(self, jid, run):
        return self.pm(run, "propose", "--job", jid, "--title", "CI runs every test twice", "--why", "both workflows run on push")

    def hub_lane(self):
        self.lane, self.hub, self.sd = "hub", self.w.device("h1", "hub"), self.sd + "-hub"
        self.L = self.pm_listener()

    def test_from_job_data_to_one_decided_proposal(self):
        self.w.history = similar()
        first, runs = self.slow_job(ci=30, usd=4.0)
        rc, out = self.propose(first, runs[0])
        self.assertEqual(rc, 0, out)
        self.end("pm")
        self.assertEqual(self.slow_job()[1], [], "a normal job")
        second, runs = self.slow_job(ci=40, minutes=25.0)
        self.assertEqual(self.propose(second, runs[0])[0], 0)
        self.assertEqual(self.propose(second, runs[0])[0], 0)
        self.end("pm")
        p, = self.w.proposals
        self.assertEqual((p["cause"], p["board_id"]), ("slow:me/app:ops-builder:ci", "agent-improvement"))
        self.assertEqual([(e["job_id"], e["excess_minutes"], e["excess_usd"]) for e in p["evidence"]],
                         [(first, 0, 3.0), (second, 5.0, 0)])
        self.assertIn("30 CI runs", p["evidence"][0]["text"])
        self.assertIn("both workflows run on push", p["evidence"][0]["text"])

        self.hub_lane()
        self.w.create_job("hub", "me/kit", "Tune", "p", board_id="agent-improvement", state="awaiting_approval", flow="v3")
        before = len(self.pms())
        self.run_for(60)
        run, = self.pms()[before:]
        self.assertIn("Event proposal:%s: " % p["id"], run[0].stdin)
        self.assertIn("both workflows run on push", run[0].stdin.split("## Why you were started")[1].split("<<<data:")[1])
        self.assertIn("5 min and 3 USD", run[0].stdin)
        p["evidence"].append(dict(p["evidence"][0], job_id="later"))
        self.end("pm")
        self.run_for(3700)
        self.restart_listener()
        self.run_for(1900)
        self.assertEqual(len(self.pms()) - before, 1, "once, not again for added evidence")
        reads = len([c for c in self.hub.calls if c[0] == "efficiency_proposals"])
        self.assertLessEqual(reads, 4, "every 30 minutes")

        rc, out = self.pm(run, "decide", "--proposal", p["id"], "--dismiss", "--why", "the second workflow is needed")
        self.assertEqual((rc, p["state"], p["decision_note"]), (0, "dismissed", "the second workflow is needed"), out)
        self.assertIn("the second workflow is needed", self.w.board_log("agent-improvement")[-1])

    def test_a_long_reason_never_hides_the_numbers(self):
        self.w.history = similar()
        for _ in range(4):
            jid, runs = self.slow_job(ci=30)
            rc, out = self.pm(runs[0], "propose", "--job", jid, "--title", "T" * 300, "--why", "both workflows run " * 200)
            self.assertEqual(rc, 0, out)
            self.end("pm")
        self.hub_lane()
        self.w.create_job("hub", "me/kit", "Tune", "p", board_id="agent-improvement", state="awaiting_approval", flow="v3")
        before = len(self.pms())
        self.run_for(60)
        said = self.pms()[before][0].stdin
        self.assertIn("from 4 jobs", said)
        self.assertEqual(said.count("30 CI runs; 5 similar jobs: median 2"), 3, "the newest three")
        self.assertEqual(said.count("Cause found by the project manager: both workflows run"), 3)

    def test_a_proposal_waits_for_a_job_on_its_board(self):
        self.w.proposals.append({"id": "e1", "cause": "repeat:abc", "board_id": "hub-fixes", "title": "T", "state": "open",
                                 "created_at": 1, "evidence": []})
        self.hub_lane()
        self.run_for(60)
        self.assertEqual(self.pms(), [])
        self.w.create_job("hub", "me/kit", "Fix", "p", board_id="hub-fixes", state="awaiting_approval", flow="v3")
        self.run_for(1900)
        self.assertEqual([env["OPSCTL_BOARD_ID"] for _, env in self.pms()], ["hub-fixes"])

    def test_the_pm_sees_the_newest_jobs_of_a_proposal_with_much_evidence(self):
        self.w.proposals.append({"id": "e1", "cause": "repeat:abc", "board_id": "hub-fixes", "title": "T", "state": "open",
                                 "created_at": 1, "evidence": [{"job_id": "job-%d" % i, "at": i, "text": "x" * 4000, "excess_minutes": 1,
                                                                "excess_usd": 0} for i in range(9)]})
        self.hub_lane()
        self.w.create_job("hub", "me/kit", "Fix", "p", board_id="hub-fixes", state="awaiting_approval", flow="v3")
        self.run_for(60)
        self.assertIn("from 9 jobs", self.said())
        self.assertIn("Job job-8:", self.said())

    def test_an_old_hub_lane_hub_logs_once(self):
        self.w.efficiency = 404
        self.hub_lane()
        self.run_for(3700)
        self.assertEqual(len([m for m in self.logs if "v3.114" in m]), 1)

    def test_another_lane_never_reads_the_proposals(self):
        self.waiting()
        self.run_for(1900)
        self.assertNotIn("efficiency_proposals", self.kinds())


class ClassicProject(ManagedProject, PmCase):
    def make_board(self):
        super().make_board()
        self.w.projects[self.board].update(mode="classic")
        self.on_board["estimate"] = SIZE

    def test_a_classic_projects_job_gets_no_signal(self):
        self.w.history = similar()
        jid = self.building()
        self.w.numbers[jid] = row(jid, ci=30)
        self.run_for(3600)
        self.w.jobs[jid].update(state="done")
        self.run_for(PROJECT_EVERY)
        self.assertEqual((self.pms(), self.L.efficiency["signals"]), ([], {}))
        self.assertNotIn("job_numbers", self.kinds())


if __name__ == "__main__":
    unittest.main()
