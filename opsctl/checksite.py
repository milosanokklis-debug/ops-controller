"""A throwaway copy of the live website for the Taskmaster (`opsctl job check-site`): the live container's image on a
free 127.0.0.1 port, with an empty database in memory, a test user, the scheduler off, no env file and no real
credentials, and the mock hub of the commit that runs. It is removed by `stop`, by the listener when the run ends, and
by the sweep when it is left over."""
import base64
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request

from opsctl import checks, config
from opsctl.updater import CONTAINER, PLANNER

USER = "taskmaster@example.test"
JOB_LABEL, STATE_LABEL = "opsctl.check", "opsctl.state"
MOCK_PORT = 4010
MOCK_FILES = ("tests/e2e/mock-hub.mjs", "tests/fixtures")
START_WAIT = 60
ADD_USER = ('const D = require("better-sqlite3"); new D(process.env.DATABASE_PATH).prepare("INSERT INTO users (id, google_sub, '
            'email, name) VALUES (?, ?, ?, ?)").run("taskmaster", "taskmaster", process.env.LOCAL_USER_EMAIL, "Taskmaster")')


class SiteError(Exception):
    pass


def _docker(run, env, *args, **kw):
    """docker's stdout; SiteError names the command, its last argument and its error."""
    what = "docker %s" % args[0] if args[0] == "exec" else "docker %s %s" % (args[0], args[-1])
    try:
        p = run(["docker", *args], env=env, capture_output=True, timeout=120, **dict({"text": True}, **kw))
    except (OSError, subprocess.SubprocessError) as e:
        raise SiteError("%s: %s" % (what, e))
    if p.returncode != 0:
        err = p.stderr if isinstance(p.stderr, str) else p.stderr.decode(errors="replace")
        raise SiteError("%s failed: %s" % (what, " ".join(err.split())[-300:]))
    return p.stdout


def copies(env, state_dir, run=subprocess.run):
    """[(container id, job id)] of this instance's website copies."""
    out = _docker(run, env, "ps", "-a", "--filter", "label=%s=%s" % (STATE_LABEL, state_dir),
                  "--format", '{{.ID}} {{.Label "%s"}}' % JOB_LABEL)
    return [tuple(line.split(" ", 1)) for line in out.splitlines()]


def remove(ids, env, run=subprocess.run):
    if ids:
        _docker(run, env, "rm", "-f", "-v", *ids)


def stop(job_id, env, state_dir, run=subprocess.run):
    remove([c for c, j in copies(env, state_dir, run) if j == job_id], env, run)


def _healthy(url):
    try:
        with urllib.request.urlopen(url + "/api/health", timeout=5) as r:
            return r.status == 200
    except (OSError, urllib.error.URLError):
        return False


def _wait(url, healthy):
    deadline = time.monotonic() + START_WAIT
    while not healthy(url):
        if time.monotonic() >= deadline:
            raise SiteError("the website copy did not answer within %d s" % START_WAIT)
        time.sleep(1)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _mock_hub(env, state_dir, here, run):
    """The mock hub's files at the commit the live website runs, as a tar."""
    path, stamp, _ = next((v for v in checks.installed(env, state_dir, here, run).values() if v[2] == PLANNER),
                          (None, None, None))
    if stamp in (None, "failed"):
        raise SiteError("this device has no record of which commit the live website runs, so its mock hub is unknown")
    p = run(["git", "-C", path, "archive", stamp, *MOCK_FILES], env=env, capture_output=True, timeout=60)
    if p.returncode != 0:
        raise SiteError("cannot read the mock hub at %s: %s" % (stamp[:12], p.stderr.decode(errors="replace").strip()[-300:]))
    return p.stdout


def start(job_id, env, state_dir, here=config.HERE, run=subprocess.run, healthy=_healthy):
    """Starts a fresh copy (one per job) and returns its address."""
    image = _docker(run, env, "inspect", "-f", "{{.Image}}", CONTAINER).strip()
    mock = _mock_hub(env, state_dir, here, run)
    stop(job_id, env, state_dir, run)
    port = _free_port()
    url, name = "http://localhost:%d" % port, "opsctl-check-%s" % job_id
    labels = ["--label", "%s=%s" % (JOB_LABEL, job_id), "--label", "%s=%s" % (STATE_LABEL, state_dir)]
    site = {"DATABASE_PATH": "/data/planner.db", "APP_URL": url, "LOCAL_USER_EMAIL": USER, "ALLOWED_EMAILS": USER,
            "OPS_HUB_URL": "http://127.0.0.1:%d" % MOCK_PORT, "OPS_HUB_ACCESS_CLIENT_ID": "check",
            "OPS_HUB_ACCESS_CLIENT_SECRET": "check", "DISABLE_SCHEDULER": "1",
            "TOKEN_ENCRYPTION_KEY": base64.b64encode(os.urandom(32)).decode()}
    try:
        _docker(run, env, "run", "-d", "--name", name, *labels, "--memory", "1g", "--tmpfs",
                "/data:uid=1000,gid=1000,mode=700", "-p", "127.0.0.1:%d:3000" % port,
                *[a for k, v in site.items() for a in ("-e", "%s=%s" % (k, v))], image)
        hub = name + "-hub"
        _docker(run, env, "create", "--name", hub, *labels, "--memory", "256m", "--network", "container:" + name,
                "--entrypoint", "node", image, "/tmp/" + MOCK_FILES[0], str(MOCK_PORT))
        _docker(run, env, "cp", "-", hub + ":/tmp", input=mock, text=False)
        _docker(run, env, "start", hub)
        _wait(url, healthy)
        _docker(run, env, "exec", name, "node", "-e", ADD_USER)
    except SiteError:
        stop(job_id, env, state_dir, run)
        raise
    return url
