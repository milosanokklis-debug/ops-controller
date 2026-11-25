"""Test doubles shared by the run, daemon and job-file tests."""
import json
import os
import subprocess
import tempfile


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def make_kit(root):
    """A kit checkout with projects/app (origin me/app) and a runs dir; returns (kit, runs_dir)."""
    kit = os.path.join(root, "kit")
    os.makedirs(kit)
    git(kit, "init", "-q")
    git(kit, "remote", "add", "origin", "https://github.com/me/new_ai_setup.git")
    app = os.path.join(kit, "projects", "app")
    os.makedirs(app)
    git(app, "init", "-q")
    git(app, "remote", "add", "origin", "https://github.com/me/app.git")
    runs = os.path.join(kit, ".git", "agent-kit", "runs")
    os.makedirs(runs)
    return kit, runs


def write_record(runs, slug, **fields):
    rec = {"slug": slug}
    rec.update(fields)
    with open(os.path.join(runs, slug + ".json"), "w") as f:
        json.dump(rec, f)


def append(runs, name, line):
    with open(os.path.join(runs, name), "a") as f:
        f.write(line + "\n")


class FakeHandle:
    """A claude process: runs for `ticks` polls, then exits with rc, printing text and session id."""

    def __init__(self, text="", sid=None, rc=0, ticks=0, pid=4242):
        self.text, self.sid, self.rc, self.ticks, self.pid = text, sid, rc, ticks, pid
        self.killed = False

    def poll(self):
        if self.killed:
            return -15
        if self.ticks > 0:
            self.ticks -= 1
            return None
        return self.rc

    @property
    def returncode(self):
        return self.poll()

    def result(self):
        return self.text, self.sid

    def kill(self):
        self.killed = True


class FakeLauncher:
    """Hands out scripted FakeHandles in order and records every launched Command and env."""

    def __init__(self, *handles):
        self.handles = list(handles)
        self.launched = []  # (Command, env)

    def add(self, *handles):
        self.handles.extend(handles)

    def launch(self, cmd, env):
        self.launched.append((cmd, env))
        if not self.handles:
            raise AssertionError("unexpected launch: %r" % (cmd.argv,))
        return self.handles.pop(0)


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, *a):
        self.calls.append(a)
        return 0


class MemHub:
    """In-process hub double for Run/daemon tests (records calls; no network)."""

    def __init__(self):
        self.calls = []
        self.questions = []

    def report(self, job_id, note, state=None):
        self.calls.append(("report", job_id, note, state))

    def ask(self, job_id, text):
        self.calls.append(("ask", job_id, text))
        self.questions.append({"id": "q%d" % (len(self.questions) + 1), "job_id": job_id, "text": text,
                               "answer": None})


def tmpdir():
    return tempfile.TemporaryDirectory()


class FakeHubCli:
    """Installs tests/fake_ops_hub.py as an `ops-hub` executable; read calls, set responses, take the hub down."""

    def __init__(self, root):
        import stat
        import sys
        self.dir = os.path.join(root, "fakehub")
        os.makedirs(self.dir, exist_ok=True)
        self.bin = os.path.join(root, "fakebin")
        os.makedirs(self.bin, exist_ok=True)
        self.path = os.path.join(self.bin, "ops-hub")
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake_ops_hub.py")
        with open(self.path, "w") as f:
            f.write("#!/bin/sh\nexec %s %s \"$@\"\n" % (sys.executable, script))
        os.chmod(self.path, os.stat(self.path).st_mode | stat.S_IEXEC)
        self.env = dict(os.environ, FAKE_HUB_DIR=self.dir, PATH=self.bin + os.pathsep + os.environ.get("PATH", ""))

    def respond(self, method, path, *replies):
        rp = os.path.join(self.dir, "responses.json")
        resp = {}
        if os.path.exists(rp):
            with open(rp) as f:
                resp = json.load(f)
        resp["%s %s" % (method, path)] = [list(r) for r in replies]
        with open(rp, "w") as f:
            json.dump(resp, f)

    def down(self, is_down=True):
        p = os.path.join(self.dir, "down")
        if is_down:
            open(p, "w").close()
        elif os.path.exists(p):
            os.remove(p)

    def calls(self):
        p = os.path.join(self.dir, "calls.jsonl")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [json.loads(l) for l in f if l.strip()]
