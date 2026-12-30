"""Job acf4b434: what the PM log says about one event."""
import unittest

from opsctl.hub import HubError
from opsctl.listen.common import _utc
from opsctl.listen.pm_log import fact
from tests.memhub3 import World


class FactTest(unittest.TestCase):
    def test_an_event_about_a_job_names_it_and_one_about_the_board_names_none(self):
        self.assertEqual(fact("failed:j1", "failed", "Job j1 failed.", "j1")["job_id"], "j1")
        for kind in ("message", "proposal", "review"):
            self.assertIsNone(fact("%s:b1:7" % kind, kind, "The owner wrote.", "b1")["job_id"], kind)

    def test_the_line_is_one_line_within_the_hubs_limit(self):
        self.assertEqual(fact("failed:j1", "failed", "a\nb  c", "j1")["line"], "a b c")
        self.assertEqual(len(fact("failed:j1", "failed", "x" * 400, "j1")["line"]), 300)

    def test_the_line_is_cut_as_the_hub_counts_it(self):
        line = fact("failed:j1", "failed", "x" + "\U0001f680" * 200, "j1")["line"]
        self.assertEqual(line, "x" + "\U0001f680" * 149)

    def test_half_a_character_in_a_line_does_not_stop_the_listener(self):
        self.assertEqual(fact("failed:j1", "failed", "Section a\ud800 failed.", "j1")["line"], "Section a failed.")


class FakeHubTest(unittest.TestCase):
    """AC-1.1: the fake hub refuses what the real one refuses (ops-hub src/routes/pm-log.ts), so a wrong report fails here."""

    def setUp(self):
        self.w = World()
        self.hub = self.w.device("d1", "work")
        now, ahead = _utc(self.w.now), _utc(self.w.now + 601)
        self.step = dict(fact("message:b1:7", "message", "The owner wrote.", "b1"), step="ended", at=now, outcome="done",
                         run_key="r-1", started_at=now)
        self.state = {"at": now, "running": dict(fact("failed:j1", "failed", "Job j1 failed.", "j1"), since=now),
                      "waiting": {"count": 1, "kind": "message", "line": "The owner wrote.", "since": None},
                      "runs": 1, "runs_day": now[:10], "limit": 20, "hold": "retry"}
        self.wrong_fact = [("line", ""), ("line", "x" * 301), ("kind", "A b"), ("kind", None)]
        self.wrong_time = ["yesterday", None, ahead]

    def refused(self, steps, state):
        with self.assertRaises(HubError) as e:
            self.hub.report_pm("b1", steps, state)
        self.assertEqual(e.exception.status, 422)

    def test_a_right_report_is_taken(self):
        self.hub.report_pm("b1", [self.step], self.state)
        self.hub.report_pm("b1", [], dict(self.state, running=None, waiting=None, runs_day=None, hold=None))

    def test_a_wrong_step_is_refused(self):
        wrong = self.wrong_fact + [("event", "e" * 201), ("job_id", ""), ("job_id", 5), ("step", "begun"), ("outcome", None),
                                   ("outcome", "gone"), ("run_key", "a b"), ("text", "x")]
        wrong += [(k, t) for k in ("at", "started_at") for t in self.wrong_time]
        for k, v in wrong:
            with self.subTest(k=k, v=v):
                self.refused([dict(self.step, **{k: v})], None)
        queued = {k: v for k, v in self.step.items() if k not in ("outcome", "started_at")}
        for more in ({"outcome": None}, {"outcome": "done"}, {"started_at": self.step["at"]}):
            with self.subTest(more=more):
                self.refused([dict(queued, step="queued", **more)], None)
        self.refused([dict(self.step, at=_utc(self.w.now - 5))], None)
        self.refused([self.step] * 21, None)
        self.refused([], None)

    def test_a_wrong_state_is_refused(self):
        wrong = [("at", t) for t in self.wrong_time] + [
            ("runs", -1), ("runs", None), ("runs", True), ("limit", "20"), ("runs_day", "today"), ("hold", "x"), ("text", "x")]
        for k, v in wrong:
            with self.subTest(k=k, v=v):
                self.refused([], dict(self.state, **{k: v}))
        for part, more in (("running", [("event", ""), ("job_id", ""), ("since", None)]), ("waiting", [("count", 0), ("since", "x")])):
            for k, v in self.wrong_fact + more + [("text", "x")]:
                with self.subTest(part=part, k=k, v=v):
                    self.refused([], dict(self.state, **{part: dict(self.state[part], **{k: v})}))
