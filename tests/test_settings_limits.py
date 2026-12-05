"""Resource budget: per-agent and all-agents RAM/CPU limits in settings.json and the limits() they give."""
import json
import os
import unittest

from opsctl import settings
from tests.fakes import tmpdir

GIB = 1024 ** 3


def load(data):
    with tmpdir() as d:
        p = os.path.join(d, "settings.json")
        with open(p, "w") as f:
            json.dump(data, f)
        return settings.load({"OPSCTL_SETTINGS": p})


class LimitsTest(unittest.TestCase):
    def test_defaults(self):
        s = load({})
        self.assertIs(s["agent_limits"], True)
        self.assertEqual((s["agent_memory_max_pct"], s["agent_cpu_quota_pct"], s["agents_memory_max_pct"],
                          s["agents_cpu_quota_pct"]), (40, 50, 75, 75))

    def test_limits_from_16_gib_8_cores(self):
        got = settings.limits(load({}), total_mem=16 * GIB, cores=8)
        self.assertAlmostEqual(got["memory_max_bytes"] / GIB, 6.4, places=2)
        self.assertEqual(got["cpu_quota_pct"], 400)
        self.assertAlmostEqual(got["slice_memory_max_bytes"] / GIB, 12.0, places=2)
        self.assertEqual(got["slice_cpu_quota_pct"], 600)
        self.assertEqual(got["check_jobs"], 2)

    def test_limits_follow_settings_and_max_builds(self):
        got = settings.limits(load({"agent_memory_max_pct": 20, "agent_cpu_quota_pct": 100, "max_builds": 10}),
                              total_mem=16 * GIB, cores=8)
        self.assertAlmostEqual(got["memory_max_bytes"] / GIB, 3.2, places=2)
        self.assertEqual(got["cpu_quota_pct"], 800)
        self.assertEqual(got["check_jobs"], 1)

    def test_limits_default_to_this_pc(self):
        got = settings.limits(load({}))
        total = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        self.assertEqual(got["memory_max_bytes"], total * 40 // 100)
        self.assertEqual(got["cpu_quota_pct"], 50 * os.cpu_count())

    def test_bad_values_are_refused(self):
        for key, bad in (("agent_memory_max_pct", 95), ("agent_memory_max_pct", 4), ("agent_cpu_quota_pct", 101),
                         ("agents_memory_max_pct", 0), ("agents_cpu_quota_pct", "75"), ("agent_cpu_quota_pct", True),
                         ("agent_limits", "yes")):
            with self.assertRaises(settings.SettingsError, msg="%s=%r" % (key, bad)):
                load({key: bad})

    def test_save_keeps_them(self):
        with tmpdir() as d:
            env = {"OPSCTL_SETTINGS": os.path.join(d, "settings.json")}
            s = settings.save(env, agent_limits=False, agents_cpu_quota_pct=60)
        self.assertEqual((s["agent_limits"], s["agents_cpu_quota_pct"]), (False, 60))
