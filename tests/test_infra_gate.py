"""The work-lane infra gate (opsctl/infra.py): estimate against Kevin's final numbers, the 25-dollar cost cap with the
owner's or the task's approval, and the Grafana free plan on the combined total, which nothing approves."""
import unittest

from opsctl import infra, settings

PR = "https://github.com/o/r/pull/1"
HEAD, NEW = "a" * 40, "b" * 40
CAPS = infra.caps(settings.DEFAULTS)
NONE = {"active_series": 0, "logs_gb_month": 0, "traces_gb_month": 0}
BASIS = {"cost": "one worker", "grafana": "one dashboard", "storage": "rows", "latency": "None expected: no path"}
NUMS = {"cost_usd_month": 10, "grafana_queries_day": 100, "grafana_active_series": 500, "grafana_logs_gb_month": 1,
        "grafana_traces_gb_month": 1, "storage_mb_month": 20, "latency_ms_p95": 5}
OWNER = {"by": "person:owner@x", "source": "owner", "at": "2026-12-01T00:00:00Z"}
TASK = {"by": "device:pc", "source": "task", "quote": "owner approves up to 35 dollars a month", "at": "2026-12-01T00:00:00Z"}


def est(approval=None, **n):
    return dict(NUMS, **n, basis=dict(BASIS), approval=approval)


def rev(sha=HEAD, approval=None, basis=None, **n):
    return {"reviewer": "qa-kevin", "sha": sha, "pr": PR, "final": dict(NUMS, **n), "basis": basis or dict(BASIS),
            "agree": True, "verdict": "PASS", "approval": approval}


def job(estimate, review, lane="work"):
    return {"id": "j1", "lane": lane, "infra_estimate": estimate, "infra_review": review}


def blocked(j, head=HEAD, others=NONE):
    return infra.merge_blocked(j, others, CAPS, {PR: head})


class CapsTest(unittest.TestCase):
    def test_defaults_are_25_dollars_and_the_grafana_free_plan(self):
        self.assertEqual(CAPS["cost_usd_month"], 25)
        self.assertEqual(CAPS["grafana_free"], {"active_series": 10000, "logs_gb_month": 50, "traces_gb_month": 50})
        self.assertEqual(CAPS["grafana_baseline"], NONE)

    def test_a_partial_setting_overrides_only_its_keys(self):
        c = infra.caps(dict(settings.DEFAULTS, infra_caps={"grafana_baseline": {"active_series": 9000}}))
        self.assertEqual(c["grafana_baseline"], {"active_series": 9000, "logs_gb_month": 0, "traces_gb_month": 0})
        self.assertEqual(c["grafana_free"]["active_series"], 10000)

    def test_cost_needs_approval_only_over_25(self):
        self.assertFalse(infra.cost_needs_approval(dict(NUMS, cost_usd_month=25), CAPS))
        self.assertTrue(infra.cost_needs_approval(dict(NUMS, cost_usd_month=25.01), CAPS))

    def test_grafana_over_counts_baseline_others_and_this_job(self):
        c = infra.caps(dict(settings.DEFAULTS, infra_caps={"grafana_baseline": {"logs_gb_month": 20}}))
        others = {"active_series": 9000, "logs_gb_month": 29, "traces_gb_month": 0}
        self.assertEqual(infra.grafana_over(NUMS, others, c), [])
        self.assertEqual(infra.grafana_over(dict(NUMS, grafana_active_series=1001, grafana_logs_gb_month=1.5), others, c),
                         ["active_series", "logs_gb_month"])

    def test_compare_within_over_and_unexplained(self):
        r = infra.compare(est(), dict(NUMS, storage_mb_month=21), dict(BASIS, latency=""))
        self.assertEqual(r["storage_mb_month"], "over")
        self.assertEqual(r["cost_usd_month"], "within")
        self.assertEqual(r["latency_ms_p95"], "unexplained")


class GateTest(unittest.TestCase):
    def test_pass_within_estimate_and_caps(self):
        self.assertIsNone(blocked(job(est(), rev())))

    def test_overrun_fixed_a_new_review_at_the_new_sha_within(self):
        j = job(est(), rev(storage_mb_month=40))
        self.assertIn("storage_mb_month", blocked(j))
        j["infra_review"] = rev(sha=NEW, storage_mb_month=15)
        self.assertIsNone(blocked(j, head=NEW))

    def test_overrun_approved_in_the_task(self):
        self.assertIsNone(blocked(job(est(), rev(approval=TASK, cost_usd_month=30))))

    def test_AC7_a_task_approval_covers_cost_only(self):
        self.assertIn("latency_ms_p95", blocked(job(est(), rev(approval=TASK, cost_usd_month=30, latency_ms_p95=50))))
        self.assertIn("storage", blocked(job(est(), rev(approval=TASK, basis=dict(BASIS, storage=""), cost_usd_month=30))))

    def test_overrun_escalated_blocked_and_helpmee_holds_every_pair(self):
        j = job(est(), rev(cost_usd_month=30, latency_ms_p95=50))
        why = blocked(j)
        self.assertIn("cost_usd_month", why)
        text = infra.helpmee_text(j, NONE, CAPS, why)
        self.assertTrue(text.startswith("HELPMEE (infra overrun)"))
        for name, e, f in (("cost_usd_month", 10, 30), ("grafana_active_series", 500, 500), ("storage_mb_month", 20, 20),
                           ("latency_ms_p95", 5, 50)):
            self.assertRegex(text, r"%s \| %s \| %s \|" % (name, e, f))
        self.assertIn("10000", text)
        self.assertIn(why, text)

    def test_hub_and_personal_lanes_are_never_blocked(self):
        for lane in ("hub", "personal"):
            self.assertIsNone(blocked(job(est(), None, lane=lane)))
            self.assertIsNone(blocked(job(est(), rev(cost_usd_month=99), lane=lane)))

    def test_a_work_job_qualified_before_the_gate_has_no_estimate_and_is_not_blocked(self):
        self.assertIsNone(blocked(job(None, None)))

    def test_no_review_or_a_stale_sha_is_blocked(self):
        self.assertIn("no QA Kevin infra review", blocked(job(est(), None)))
        self.assertIn("stale", blocked(job(est(), rev()), head=NEW))

    def test_25_dollars_exactly_passes_30_without_approval_is_blocked(self):
        self.assertIsNone(blocked(job(est(cost_usd_month=25), rev(cost_usd_month=25))))
        why = blocked(job(est(cost_usd_month=30), rev(cost_usd_month=30)))
        self.assertIn("25", why)
        self.assertIn("approval", why)

    def test_owner_approved_estimate_of_35_accepts_a_final_33_not_40(self):
        self.assertIsNone(blocked(job(est(OWNER, cost_usd_month=35), rev(cost_usd_month=33))))
        self.assertIn("cost_usd_month", blocked(job(est(OWNER, cost_usd_month=35), rev(cost_usd_month=40))))

    def test_grafana_over_the_free_plan_is_blocked_whatever_is_approved(self):
        others = {"active_series": 9600, "logs_gb_month": 0, "traces_gb_month": 0}
        j = job(est(OWNER), rev(approval=TASK))
        why = blocked(j, others=others)
        self.assertIn("Grafana", why)
        self.assertIn("cannot be approved", why)
        j["infra_review"]["approval"] = OWNER
        self.assertIsNotNone(blocked(j, others=others))

    def test_an_unexplained_number_needs_approval_on_the_review(self):
        self.assertIn("unexplained", blocked(job(est(), rev(basis=dict(BASIS, storage="")))))
        self.assertIsNone(blocked(job(est(), rev(basis=dict(BASIS, storage=""), approval=OWNER))))


if __name__ == "__main__":
    unittest.main()


class SettingsTest(unittest.TestCase):
    def load(self, caps):
        import json
        import os
        import tempfile
        d = tempfile.mkdtemp()
        p = os.path.join(d, "settings.json")
        with open(p, "w") as f:
            json.dump({"infra_caps": caps}, f)
        return settings.load({"OPSCTL_SETTINGS": p})

    def test_infra_caps_load_and_bad_values_are_refused(self):
        s = self.load({"grafana_baseline": {"active_series": 2000}})
        self.assertEqual(infra.caps(s)["grafana_baseline"]["active_series"], 2000)
        for bad in ({"cost_usd_month": -1}, {"cost_usd_month": "25"}, {"grafana_free": {"series": 1}},
                    {"grafana_baseline": {"logs_gb_month": True}}, {"approve_grafana": True}, []):
            with self.assertRaises(settings.SettingsError, msg=bad):
                self.load(bad)
