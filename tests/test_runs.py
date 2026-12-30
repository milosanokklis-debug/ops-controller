"""Contract v3.18: the counts-only run row (opsctl/runs.py) and the hub calls that carry it."""
import json
import os
import unittest

from opsctl import hub as hubmod
from opsctl import runs
from opsctl.outbox import Outbox
from tests.fakes import FakeHubCli, tmpdir

MARK = "SECRET-PROMPT-MARKER"


def res(inp, out, cr, cw, total, since=None, model="claude-opus-4-8", turns=2, dur=1000, **kw):
    d = {"type": "result", "subtype": "success", "is_error": False, "result": MARK, "num_turns": turns,
         "duration_ms": dur, "total_cost_usd": total, "modelUsage": {model: {"costUSD": total}},
         "usage": {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cr,
                   "cache_creation_input_tokens": cw}}
    if since is not None:
        d["model_usage_since_last_result"] = {model: {"costUSD": since}}
    d.update(kw)
    return json.dumps(d)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()

    def tearDown(self):
        self.tmp.cleanup()

    def log(self, *lines, tail=""):
        p = os.path.join(self.tmp.name, "1700000000-3.json")
        head = [json.dumps({"type": "user", "message": MARK, "cwd": "/home/" + MARK}), "not json at all"]
        with open(p, "w") as f:
            f.write("\n".join(head + list(lines)) + "\n" + tail)
        return p

    def rep(self, p, **kw):
        body = runs.run_report("builder", "j1", p, 1700000000, kw.pop("ended", 1700000100), None, **kw)
        self.assertTrue(set(body) <= runs.KEYS)
        self.assertNotIn(MARK, json.dumps(body))
        return body


class CountTest(Base):
    def test_cumulative_cost_is_not_summed(self):
        b = self.rep(self.log(res(10, 1, 100, 5, 0.10, 0.10), res(20, 2, 200, 6, 0.25, 0.15),
                              res(30, 3, 300, 7, 0.45, 0.20)))
        self.assertEqual(b["cost_usd"], 0.45)
        self.assertEqual((b["input_tokens"], b["output_tokens"], b["cache_read_tokens"], b["cache_write_tokens"]),
                         (60, 6, 600, 18))
        self.assertEqual((b["num_turns"], b["duration_ms"]), (6, 3000))
        self.assertEqual((b["run_key"], b["outcome"], b["model"], b["job_id"]),
                         ("1700000000-3", "done", "claude-opus-4-8", "j1"))
        self.assertEqual(b["started_at"], "2023-11-14T22:13:20Z")

    def test_resumed_session_counts_only_its_own_work(self):
        self.assertEqual(self.rep(self.log(res(1, 1, 1, 1, 0.60, 0.05)))["cost_usd"], 0.05)

    def test_a_resumed_run_with_only_a_session_total_reports_no_cost(self):
        p = self.log(res(1, 1, 1, 1, 0.60))
        b = self.rep(p, resumed=True)
        self.assertNotIn("cost_usd", b)
        self.assertEqual((b["input_tokens"], b["outcome"], b["model"]), (1, "done", "claude-opus-4-8"))
        self.assertEqual(self.rep(p)["cost_usd"], 0.60)

    def test_a_resumed_run_that_starts_with_its_own_cost_counts_later_totals_from_there(self):
        p = self.log(res(1, 1, 0, 0, 0.60, 0.05), res(1, 1, 0, 0, 0.70))
        self.assertEqual(self.rep(p, resumed=True)["cost_usd"], 0.15)

    def test_a_resumed_run_whose_first_result_has_only_the_total_reports_no_cost(self):
        self.assertNotIn("cost_usd", self.rep(self.log(res(1, 1, 0, 0, 0.60), res(1, 1, 0, 0, 0.70, 0.10)), resumed=True))

    def test_cut_tail_is_ignored(self):
        b = self.rep(self.log(res(10, 1, 0, 0, 0.1, 0.1), tail=res(5, 5, 5, 5, 9, 9)[:40]))
        self.assertEqual((b["input_tokens"], b["cost_usd"]), (10, 0.1))

    def test_no_result_line(self):
        p = self.log()
        b = self.rep(p)
        self.assertEqual((b["outcome"], b["input_tokens"], "cost_usd" in b, "model" in b), ("unknown", 0, False, False))
        self.assertEqual(self.rep(p, killed=True)["outcome"], "killed")
        self.assertEqual(runs.run_report("builder", "j1", p + ".gone", 1, 2)["outcome"], "unknown")

    def test_fallback_delta_without_since_last_result(self):
        b = self.rep(self.log(res(1, 1, 0, 0, 0.30, 0.30), res(1, 1, 0, 0, 0.50), res(1, 1, 0, 0, 0.55)))
        self.assertEqual(b["cost_usd"], 0.55)

    def test_error_outcome_and_given_outcome(self):
        p = self.log(res(1, 1, 0, 0, 0.1, 0.1, is_error=True))
        self.assertEqual(self.rep(p)["outcome"], "error")
        self.assertEqual(runs.run_report("builder", "j1", p, 1, 2, "killed")["outcome"], "killed")

    def test_bad_model_dropped(self):
        self.assertNotIn("model", self.rep(self.log(res(1, 1, 0, 0, 0.1, 0.1, model="has space"))))

    def test_start_row_has_no_counts(self):
        b = runs.run_report("console", None, self.log(res(1, 1, 0, 0, 1, 1)), 1700000000, None)
        self.assertEqual(b, {"run_key": "1700000000-3", "role": "console", "job_id": None,
                             "started_at": "2023-11-14T22:13:20Z"})

    def test_nothing_without_a_log_or_role(self):
        self.assertIsNone(runs.run_report("builder", "j", None, 1, 2))
        self.assertIsNone(runs.run_report("hacker", "j", self.log(), 1, 2))


class HubCallsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.fake = FakeHubCli(self.tmp.name)
        self.hub = hubmod.CliHub(cli="ops-hub", env=self.fake.env, outbox=Outbox(os.path.join(self.tmp.name, "ob")))

    def tearDown(self):
        self.tmp.cleanup()

    def sent(self):
        return [(c[1], c[2]) for c in self.fake.calls()]

    def test_windows_true_false_never_raises(self):
        w = {"five_hour": {"pct": 1.0, "resets_at": 5, "status": None}}
        self.assertTrue(self.hub.put_usage_windows(w, "stream", "2026-01-01T00:00:00Z"))
        for st in (404, 422, 500):
            self.fake.respond("PUT", "/usage/windows", [st, {}])
            self.assertFalse(self.hub.put_usage_windows(w, "stream", "2026-01-01T00:00:00Z"))
        self.fake.down()
        self.assertFalse(self.hub.put_usage_windows(w, "stream", "2026-01-01T00:00:00Z"))

    def test_old_hub_404_is_dropped_and_blocks_nothing(self):
        self.fake.respond("POST", "/runs", [404, {"error": "not_found"}])
        self.assertIs(self.hub.post_run({"run_key": "a", "role": "builder", "started_at": "x"}), False)
        self.assertIs(self.hub.report("j1", "note"), True)
        self.assertEqual(self.hub.outbox.count(), 0)
        self.assertEqual(self.sent(), [("POST", "/runs"), ("POST", "/queue/j1/report")])

    def test_post_run_does_not_raise_when_the_hub_is_down(self):
        self.fake.down()
        self.assertIsNone(self.hub.post_run({"run_key": "a"}))
        self.assertEqual(self.hub.outbox.count(), 1)


class AgentTest(Base):
    """hub-lane-controller step 5: each run's row says which agent ran (contract v3.41, optional)."""

    def test_end_row_carries_a_valid_agent(self):
        body = runs.run_report("builder", "j1", self.log(res(1, 1, 0, 0, 0.1)), 1700000000, 1700000100, None,
                               agent="ui-layout")
        self.assertEqual(body["agent"], "ui-layout")
        self.assertTrue(set(body) <= runs.KEYS)

    def test_invalid_agent_is_dropped(self):
        p = self.log(res(1, 1, 0, 0, 0.1))
        for bad in ("UI-Forge", "-x", "", "a" * 65, "a b", 7, None):
            body = runs.run_report("builder", "j1", p, 1700000000, 1700000100, None, agent=bad)
            self.assertNotIn("agent", body, bad)
        self.assertEqual(runs.run_report("builder", "j1", p, 1700000000, 1700000100, None,
                                         agent="qol:a." + "b" * 58)["agent"], "qol:a." + "b" * 58)



class AgentOnEveryRowTest(Base):
    """Job 839dfb2e step 1: the start row carries the agent; qa-kevin and scribe runs are reported."""

    def test_start_row_carries_the_agent(self):
        b = runs.run_report("builder", "j1", self.log(), 1700000000, None, agent="ops-builder")
        self.assertEqual(b["agent"], "ops-builder")

    def test_qa_kevin_reports_as_the_hub_role_qa(self):
        b = runs.run_report("qa-kevin", "j1", self.log(), 1700000000, agent="qa-kevin")
        self.assertIsNotNone(b)
        self.assertEqual(b["role"], "qa")

    def test_manager_reports_as_the_hub_role_scribe_with_its_agent(self):
        b = runs.run_report("manager", "plan1", self.log(), 1700000000, agent="project-manager")
        self.assertEqual((b["role"], b["agent"], b["job_id"]), ("scribe", "project-manager", "plan1"))

    def test_scribe_reports_as_scribe(self):
        self.assertEqual(runs.run_report("scribe", "j1", self.log(), 1700000000, agent="project-scribe")["role"],
                         "scribe")
