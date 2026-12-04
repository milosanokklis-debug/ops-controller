"""hub-lane-controller step 6: every heartbeat carries cpu, mem, swap, disk and load metrics (contract v3.41)."""
import subprocess
import json
import unittest
from unittest import mock

from opsctl.hub import CliHub
from tests.test_listener import Case

STAT1 = "cpu  100 0 100 700 100 0 0 0 0 0\ncpu0 1 2 3 4\nintr 5\n"
STAT2 = "cpu  200 0 200 1300 300 0 0 0 0 0\ncpu0 1 2 3 4\nintr 9\n"  # +200 busy, +800 idle+iowait: 20 %
MEMINFO = ("MemTotal:       16000000 kB\nMemFree:  1000000 kB\nMemAvailable:    4000000 kB\n"
           "SwapTotal:       2000000 kB\nSwapFree:        1500000 kB\n")
KEYS = {"cpu_pct", "mem_pct", "swap_pct", "disk_free_gb", "load1"}


class Rec:
    def __init__(self):
        self.beats = []

    def heartbeat(self, running, disk_free, metrics=None):
        self.beats.append((running, disk_free, metrics))
        return True


def reader(files):
    def read(path):
        if path not in files:
            raise OSError("no " + path)
        return files[path]
    return read


class HeartbeatMetricsTest(Case):
    def beat(self, files):
        with mock.patch("opsctl.metrics._read", reader(files)), mock.patch("os.getloadavg", lambda: (1.234, 1, 1)):
            self.L._heartbeat(self.w.now)
        return self.L.hub.beats[-1]

    def test_metrics_on_every_heartbeat(self):
        self.L = self.make(hub=Rec())
        self.beat({"/proc/stat": STAT1, "/proc/meminfo": MEMINFO})
        running, disk, m = self.beat({"/proc/stat": STAT2, "/proc/meminfo": MEMINFO})
        self.assertEqual(disk, 50.0)
        self.assertEqual(set(m), KEYS)
        self.assertEqual(m, {"cpu_pct": 20.0, "mem_pct": 75.0, "swap_pct": 25.0, "disk_free_gb": 50.0, "load1": 1.2})

    def test_no_swap_is_zero(self):
        self.L = self.make(hub=Rec())
        info = MEMINFO.replace("SwapTotal:       2000000", "SwapTotal:       0").replace("1500000", "0")
        m = self.beat({"/proc/stat": STAT1, "/proc/meminfo": info})[2]
        self.assertEqual(m["swap_pct"], 0.0)
        for k in ("cpu_pct", "mem_pct", "swap_pct"):
            self.assertTrue(0 <= m[k] <= 100, (k, m[k]))

    def test_proc_unreadable_still_beats(self):
        self.L = self.make(hub=Rec(), disk_free=lambda: 7.5)
        with mock.patch("os.getloadavg", side_effect=OSError):
            running, disk, m = self.beat({})
        self.assertEqual(disk, 7.5)
        self.assertEqual(m, {"disk_free_gb": 7.5})


class CliHubHeartbeatTest(unittest.TestCase):
    def body(self, *args):
        seen = []

        def run(argv, **kw):
            seen.append(json.loads(argv[4]))
            return subprocess.CompletedProcess(argv, 0, "{}", "200 OK")
        with mock.patch("opsctl.hub.subprocess.run", run):
            self.assertTrue(CliHub().heartbeat(*args))
        return seen[0]

    def test_metrics_sent_only_when_there_are_some(self):
        self.assertEqual(self.body(1, 12.5), {"running_jobs": 1, "disk_free_gb": 12.5})
        self.assertEqual(self.body(1, 12.5, {}), {"running_jobs": 1, "disk_free_gb": 12.5})
        self.assertEqual(self.body(1, 12.5, {"load1": 0.5}),
                         {"running_jobs": 1, "disk_free_gb": 12.5, "metrics": {"load1": 0.5}})


if __name__ == "__main__":
    unittest.main()
