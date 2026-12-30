"""Test doubles shared by the listener, hub and job tests."""
import json
import os
import subprocess
import tempfile

from opsctl import agents


def git(cwd, *args):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


class RepoReads:
    """What gh answers about a repo: the checks main requires, its greenlight.yml (None: no such file) and a PR's changed
    files. A value of False makes that call fail. Calls: `reads`."""

    def __init__(self):
        self.required, self.greenlight, self.files, self.reads = [], None, [], []

    def __call__(self, argv):
        """(rc, output), or None for every other call."""
        path = argv[1] if argv[0] == "api" and len(argv) > 1 else ""
        if "/rules/branches/" in path:
            said = self.required is not False and [{"type": "required_status_checks", "parameters": {
                "required_status_checks": [{"context": c} for c in self.required]}}]
        elif "/contents/.github/workflows/greenlight.yml" in path:
            said = self.greenlight
        elif "/files" in path:
            said = self.files if self.files is False else "".join(json.dumps([f, None]) + "\n" for f in self.files)
        else:
            return None
        self.reads.append(path)
        if said is None:
            return 1, "gh: Not Found (HTTP 404)"
        if said is False:
            return 1, "gh: HTTP 502"
        return 0, said if isinstance(said, str) else json.dumps(said)


def agent_of(cmd):
    """The agent a launch is for: its --agent, else the managed planning role whose task opens the prompt, else ops-builder
    when the tools and denies are those of its table entry."""
    if "--agent" in cmd.argv:
        return cmd.argv[cmd.argv.index("--agent") + 1]
    planner = next((r for r in agents.MANAGED_QUALIFIERS.values() if cmd.stdin.startswith(agents.TABLE[r]["task"])), None)
    if planner:
        return planner
    entry = agents.TABLE["ops-builder"]
    if cmd.argv[cmd.argv.index("--tools") + 1] != ",".join(entry["tools"]) or not set(entry["deny"]) <= set(cmd.argv):
        raise AssertionError("no agent and not the ops-builder entry: %r" % (cmd.argv,))
    return "ops-builder"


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

    def memory_note(self):
        return None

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
    """In-process hub double for the listener and job tests (records calls; no network)."""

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
