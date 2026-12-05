"""lane-sweep-controller: `opsctl sweep` plans, then removes only the safe kinds; live jobs, the other instance's
folders and the owner's processes are never touched."""
import fcntl
import glob
import io
import json
import os
import subprocess
import time
import unittest

from opsctl import state
from opsctl.hub import HubError
from tests.fakes import tmpdir

try:
    from opsctl import sweep
except ImportError:  # red: the module does not exist yet
    sweep = None

DAY = 86400
LIVE, DONE, DONE2 = "11111111-live", "22222222-done", "33333333-done"


class Hub:
    """The two hub calls a sweep reads, and what it posts."""

    def __init__(self, jobs):
        self.all, self.down, self.sweeps, self.findings = jobs, False, [], []

    def jobs(self, open_only=False, **_):
        if self.down:
            raise HubError("hub unreachable: fetch failed")
        return [dict(j) for j in self.all if not (open_only and j["state"] in ("done", "failed", "dead"))]

    def post_sweep(self, body):
        self.sweeps.append(json.loads(json.dumps(body)))
        return dict(body, id="s1")

    def post_finding(self, body):
        self.findings.append(body)
        return 201, {"id": "f1"}


def no_tools(argv, **_):
    return subprocess.CompletedProcess(argv, 1, "", "not here")


def age(path, days, now):
    """Set path and everything under it to be days old (symlinks themselves, never their targets)."""
    t = now - days * DAY
    for d, dirs, files in os.walk(path, topdown=False):
        for n in dirs + files:
            os.utime(os.path.join(d, n), (t, t), follow_symlinks=False)
    os.utime(path, (t, t), follow_symlinks=False)


class Base(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(sweep, "opsctl.sweep is missing")
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        h = self.h = os.path.realpath(self.tmp.name)
        self.now = time.time()
        self.sd = os.path.join(h, ".local", "state", "opsctl")
        self.root = os.path.join(h, "code")
        self.other_sd = os.path.join(h, ".local", "state", "opsctl-hub")
        self.other_root = os.path.join(h, "code-hub")
        self.tmpd = os.path.join(h, "tmp")
        self.proc = os.path.join(h, "proc")
        for d in (self.sd, self.root, self.other_sd, self.other_root, self.tmpd, self.proc):
            os.makedirs(d)
        self.hub = Hub([{"id": LIVE, "state": "building"}, {"id": DONE, "state": "done"},
                        {"id": DONE2, "state": "dead"}])
        self.out = io.StringIO()
        self.kills = []
        self.tools = no_tools

    def folder(self, path, days, files=("f",)):
        os.makedirs(path, exist_ok=True)
        for n in files:
            with open(os.path.join(path, n), "w") as f:
                f.write("x" * 1024)
        age(path, days, self.now)
        return path

    def sweep(self, dry_run=False, **kw):
        args = dict(out=self.out, run=lambda argv, **k: self.tools(argv, **k), proc_root=self.proc,
                    kill=lambda pid, sig: self.kills.append((pid, sig)),
                    other_roots=[self.other_sd, self.other_root], home=self.h, tmp_dir=self.tmpd, lane="personal",
                    stop_wait=0)
        args.update(kw)
        return sweep.run(self.hub, self.sd, self.root, self.now, dry_run=dry_run, **args)

    def plans(self):
        return sorted(glob.glob(os.path.join(self.sd, "sweep", "plan-*.json")))


class QualifyTmpTest(Base):
    def qualify(self):
        q = os.path.join(self.sd, "qualify")
        other = self.folder(os.path.join(self.other_sd, "qualify", DONE2), 5)
        return {"old_done": self.folder(os.path.join(q, DONE), 3), "old_live": self.folder(os.path.join(q, LIVE), 3),
                "new_done": self.folder(os.path.join(q, "44444444-done"), 1), "other": other}

    def test_only_an_old_qualify_folder_of_a_job_not_live_goes(self):
        self.hub.all.append({"id": "44444444-done", "state": "done"})
        f = self.qualify()
        link = os.path.join(self.sd, "qualify", DONE2)
        os.symlink(f["other"], link)
        self.assertEqual(self.sweep(), 0)
        self.assertFalse(os.path.exists(f["old_done"]))
        for k in ("old_live", "new_done", "other"):
            self.assertTrue(os.path.isdir(f[k]), k)
        self.assertTrue(os.path.islink(link))

    def test_newest_file_within_two_levels_sets_the_age(self):
        d = self.folder(os.path.join(self.sd, "qualify", DONE), 3)
        sub = self.folder(os.path.join(d, "a"), 3)
        with open(os.path.join(sub, "fresh"), "w") as f:
            f.write("x")
        self.sweep()
        self.assertTrue(os.path.isdir(d))

    def test_listener_slot_keeps_a_job_the_hub_calls_done(self):
        d = self.folder(os.path.join(self.sd, "qualify", DONE), 3)
        state.save(self.sd, {"listener": {"slots": {DONE: {"role": "qualifier", "pid": None}}}})
        self.sweep()
        self.assertTrue(os.path.isdir(d))

    def test_dry_run_removes_nothing_and_writes_the_plan(self):
        f = self.qualify()
        self.assertEqual(self.sweep(dry_run=True), 0)
        self.assertTrue(os.path.isdir(f["old_done"]))
        plan = json.load(open(self.plans()[-1]))
        targets = [i["target"] for i in plan["items"]]
        self.assertIn(f["old_done"], targets)
        self.assertNotIn(f["old_live"], targets)
        item = [i for i in plan["items"] if i["target"] == f["old_done"]][0]
        self.assertEqual(item["kind"], "qualify")
        self.assertGreater(item["size_mb"], 0)
        self.assertTrue(item["reason"])

    def test_hub_down_removes_nothing(self):
        f = self.qualify()
        self.hub.down = True
        self.sweep()
        self.assertTrue(os.path.isdir(f["old_done"]))
        self.assertIn("hub", self.out.getvalue())

    def test_tmp_entries(self):
        uid = os.getuid()
        keep = [self.folder(os.path.join(self.sd, "tmp", "new"), 0.5),
                self.folder(os.path.join(self.tmpd, "other-x"), 3),
                self.folder(os.path.join(self.tmpd, "claude-%d" % uid), 3),
                self.folder(os.path.join(self.tmpd, "claude-" + LIVE), 3),
                self.folder(os.path.join(self.tmpd, "opsctl-new"), 0.5)]
        gone = [self.folder(os.path.join(self.sd, "tmp", "old"), 2),
                self.folder(os.path.join(self.tmpd, "opsctl-x"), 2),
                self.folder(os.path.join(self.tmpd, "playwright123"), 2)]
        log = os.path.join(self.tmpd, "claude-lint.log")
        with open(log, "w") as f:
            f.write("x")
        age(log, 2, self.now)
        gone.append(log)
        self.sweep()
        for p in keep:
            self.assertTrue(os.path.exists(p), p)
        for p in gone:
            self.assertFalse(os.path.exists(p), p)

    def test_plan_files_keep_the_last_ten(self):
        for n in range(12):
            self.now += 60
            self.sweep(dry_run=True)
        self.assertEqual(len(self.plans()), 10)

    def test_a_second_sweep_is_busy(self):
        d = self.folder(os.path.join(self.sd, "qualify", DONE), 3)
        os.makedirs(os.path.join(self.sd, "sweep"), exist_ok=True)
        fd = os.open(os.path.join(self.sd, "sweep", ".lock"), os.O_RDWR | os.O_CREAT)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.assertEqual(self.sweep(), 0)
        self.assertIn("busy", self.out.getvalue())
        self.assertTrue(os.path.isdir(d))


if __name__ == "__main__":
    unittest.main()
