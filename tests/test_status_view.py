"""opsctl status: slots, live builders, listener unit, dropped log, controller HEAD; read-only, fast, rc 0."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from opsctl import status
from tests.test_orchestrator_guard import child_cpu

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SLOTS = {
    "j-run": {"job_id": "j-run", "role": "builder", "state": "running", "pid": 123, "session_id": "s1",
              "cwd": "/x", "repos": ["me/app"]},
    "j-q": {"job_id": "j-q", "role": "builder", "state": "queued", "pid": None, "repos": ["me/app"]},
    "j-dead": {"job_id": "j-dead", "role": "builder", "state": "dead", "pid": 99, "session_id": "s3",
               "why": "exited rc 1", "repos": ["me/lib"]},
}


def script(path, body):
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + body + "\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "state")
        os.makedirs(self.state)
        self.bin = os.path.join(self.tmp.name, "bin")
        os.makedirs(self.bin)
        self.marker = os.path.join(self.tmp.name, "hub-ran")
        script(os.path.join(self.bin, "ops-hub"), "touch %s\necho '[{\"id\":\"j-9\",\"state\":\"building\"}]'\n"
                                                  "echo '200 OK' >&2" % self.marker)
        script(os.path.join(self.bin, "systemctl"), "echo active")
        self.env = dict(os.environ, OPSCTL_STATE_DIR=self.state, HOME=self.tmp.name,
                        PATH=self.bin + os.pathsep + "/usr/bin:/bin", OPS_HUB_URL="http://127.0.0.1:9")
        self.env.pop("OPS_HUB_CLI", None)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, data):
        p = os.path.join(self.state, name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))

    def run_cli(self, *args, env=None):
        t = time.monotonic()
        p, cpu = child_cpu(lambda: subprocess.run(
            [sys.executable, "-m", "opsctl", "status"] + list(args), cwd=ROOT, env=env or self.env,
            capture_output=True, text=True, timeout=30))
        p.cpu = cpu
        p.wall = time.monotonic() - t
        return p

    def fake_state(self):
        self.put("state.json", {"listener": {"slots": SLOTS, "saved_at": 5.5,
                                             "aux": {"j-1:steven": {"job_id": "j-1", "role": "steven", "pid": 7}}}})
        self.put("outbox/dropped.log", "a 1\nb 2\n2026-11-29T01:02:03Z 00001.json 404 POST /x\n")
        self.put("update/last.json", {"status": "ok", "finished_at": "2026-11-29T05:12:00Z", "repos": []})


class GatherTest(Base):
    def gather(self, **kw):
        kw.setdefault("alive", lambda pid, sid: pid == 123)
        return status.gather(self.state, self.env, **kw)

    def test_slots_builders_counts(self):
        self.fake_state()
        d = self.gather()
        by = {s["job_id"]: s for s in d["slots"]}
        self.assertEqual((by["j-run"]["alive"], by["j-q"]["alive"], by["j-dead"]["alive"]), (True, None, False))
        self.assertEqual(by["j-q"]["repos"], ["me/app"])
        self.assertEqual(d["builders_live"], [123])
        self.assertEqual((d["outbox"]["dropped"], d["outbox"]["pending"]), (3, 0))
        self.assertEqual(d["outbox"]["dropped_last"], "2026-11-29T01:02:03Z 00001.json 404 POST /x")
        self.assertEqual(d["update"]["status"], "ok")
        self.assertEqual(d["listener"], {"unit": "opsctl-listen.service", "state": "active", "saved_at": 5.5})
        self.assertEqual(d["aux"][0]["pid"], 7)
        self.assertIsNone(d["hub"])

    def test_old_and_garbage_slots_degrade(self):
        self.put("state.json", {"listener": {"slots": {"a": "junk", "b": {"role": "builder", "pid": "x"},
                                                       "c": {"role": "builder", "state": "running"}}}})
        self.put("update/last.json", "{garbage")
        d = self.gather()
        self.assertEqual(sorted(s["job_id"] for s in d["slots"]), ["b", "c"])
        self.assertEqual(d["builders_live"], [])
        self.assertTrue(any("slot a" in e for e in d["errors"]))
        self.assertTrue(any("last.json" in e for e in d["errors"]))

    def test_head_from_git_repo_and_non_git(self):
        repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(repo)
        g = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(g + ["init", "-q"], check=True)
        subprocess.run(g + ["commit", "-q", "--allow-empty", "-m", "x"], check=True)
        sha = subprocess.run(g + ["rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
        self.assertEqual(self.gather(here=repo)["controller"]["head"], sha)
        none = os.path.join(self.tmp.name, "plain")
        os.makedirs(none)
        self.assertIsNone(self.gather(here=none)["controller"]["head"])
        self.assertIn("controller: unknown (unknown)", status.text(self.gather(here=none)))

    def test_probes_run_concurrently(self):
        together = threading.Barrier(2, timeout=10)

        def run(argv, **kw):
            if argv[0] == "git":
                together.wait()  # breaks when the two git probes run one after another
            return subprocess.CompletedProcess(argv, 0, "abc\n", "")

        self.assertEqual(self.gather(run=run, deadline=30)["controller"]["head"], "abc")

    def test_no_systemctl_is_unknown(self):
        env = dict(self.env, PATH=os.path.join(self.tmp.name, "empty"))
        d = status.gather(self.state, env, here=self.tmp.name)
        self.assertEqual(d["listener"]["state"], "unknown")

    def test_inactive_prints_word_with_rc_3(self):
        script(os.path.join(self.bin, "systemctl"), "echo inactive; exit 3")
        self.assertEqual(self.gather()["listener"]["state"], "inactive")

    def test_no_outbox_dir_stays_absent(self):
        self.gather()
        self.assertFalse(os.path.exists(os.path.join(self.state, "outbox")))


    def test_autostart_line(self):
        d = self.gather()
        self.assertIn("autostart", d)
        gap = {"state": "gap", "detail": "disabled", "fix": "x"}
        d["autostart"] = [dict(gap, part="ops-hub-backup.timer"), dict(gap, part="kokoro"),
                          {"part": "linger", "state": "ok", "detail": "on", "fix": None}]
        self.assertIn("autostart: 2 gaps (ops-hub-backup.timer, kokoro): run opsctl doctor", status.text(d))
        d["autostart"] = [{"part": "linger", "state": "ok", "detail": "on", "fix": None}]
        self.assertIn("autostart: ok", status.text(d).splitlines())
        d["autostart"] = None
        self.assertIn("autostart: unknown", status.text(d).splitlines())
        self.assertIn('"autostart"', status.as_json(self.gather()))

    def test_control_chars_render_as_spaces(self):
        bad = "x\x1b[2J\ry"
        self.fake_state()
        d = self.gather()
        d["slots"][0]["why"] = bad
        d["slots"][0]["state"] = "dead"
        d["update"]["instances"] = [{"instance": "default", "finished_at": None, "trigger": None, "status": "failed",
                                     "controller": None, "next_retry": None, "notices": [],
                                     "items": ["app: failed: " + bad]}]
        d["outbox"]["dropped_last"] = bad
        d["hub"] = {"ok": False, "jobs": None, "error": bad}
        d["errors"] = [bad]
        out = status.job_lines(d) + status.text(d).split("\n")
        self.assertTrue(all(line.isprintable() for line in out), out)
        self.assertIn("hub: unreachable (x [2J y)", out)
        self.assertIn("dropped: 3, last: x [2J y", out)


class ParTest(unittest.TestCase):
    def test_runs_concurrently_and_drops_what_misses_the_deadline(self):
        together = threading.Barrier(3, timeout=10)
        self.assertEqual(status.par([lambda i=i: (together.wait(), i)[1] for i in range(3)], 30), [0, 1, 2])
        release = threading.Event()
        self.addCleanup(release.set)
        self.assertEqual(status.par([lambda: release.wait(60)], 0.2), [None])


class CliTest(Base):
    def test_text_lines(self):
        self.fake_state()
        p = self.run_cli()
        self.assertEqual(p.returncode, 0, p.stderr)
        for want in ("listener: opsctl-listen.service active",
                     "job j-run: builder running in /x (repo me/app; pid 123",
                     "job j-q: builder queued (repo me/app)",
                     "job j-dead: builder dead (repo me/lib; pid 99 gone: exited rc 1)",
                     "builders live: none",
                     "dropped: 3, last: 2026-11-29T01:02:03Z 00001.json 404 POST /x",
                     "update: last 2026-11-29T05:12:00Z ok (0 skipped)", "controller: "):
            self.assertIn(want, p.stdout)
        self.assertFalse(os.path.exists(self.marker))
        self.assertLess(p.cpu, 2)

    def test_json_only_and_no_writes(self):
        self.fake_state()
        before = sorted(os.walk(self.state))
        p = self.run_cli("--json")
        self.assertEqual(p.returncode, 0, p.stderr)
        d = json.loads(p.stdout)
        self.assertEqual({s["job_id"]: s["state"] for s in d["slots"]},
                         {"j-run": "running", "j-q": "queued", "j-dead": "dead"})
        self.assertEqual((d["outbox"]["dropped"], d["update"]["status"]), (3, "ok"))
        self.assertIn("head", d["controller"])
        self.assertIsNone(d["hub"])
        self.assertFalse(os.path.exists(self.marker))
        self.assertEqual(before, sorted(os.walk(self.state)))

    def test_hub_flag(self):
        p = self.run_cli("--hub")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertTrue(os.path.exists(self.marker))
        self.assertIn("hub: 1 jobs (j-9 building)", p.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.state, "outbox")))
        d = json.loads(self.run_cli("--hub", "--json").stdout)
        self.assertTrue(d["hub"]["ok"])

    def test_hub_down_rc0(self):
        script(os.path.join(self.bin, "ops-hub"), "exit 1")
        p = self.run_cli("--hub")
        self.assertEqual(p.returncode, 0)
        self.assertIn("hub: unreachable", p.stdout)

    def test_corrupt_state_rc0(self):
        self.put("state.json", "{not json")
        for args in ((), ("--json",)):
            p = self.run_cli(*args)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertNotIn("Traceback", p.stderr)
        self.assertTrue(json.loads(self.run_cli("--json").stdout)["errors"])
        self.put("state.json", {"listener": {"slots": {"a": 5, "b": {"pid": "x"}}, "aux": []}})
        self.assertEqual(self.run_cli().returncode, 0)

    def test_hanging_probes_do_not_hang_status(self):
        for t in ("secret-tool", "systemctl", "loginctl", "gh", "git"):
            script(os.path.join(self.bin, t), "exec sleep 60")
        for args in ((), ("--json",)):
            p = self.run_cli(*args)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertLess(p.wall, 20, args)
        self.assertIn("keychain did not answer", self.run_cli().stdout)
        self.assertEqual(json.loads(self.run_cli("--json").stdout)["listener"]["state"], "unknown")


if __name__ == "__main__":
    unittest.main()
