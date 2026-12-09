"""`opsctl audit selftest`: each auditor must still find the defects planted in seeded fixtures (hub v3.42 selftest).

agent-audit, hub-audit and agent-improver run one real session each on a fixture copied into a temp tree, in
self-test mode (OPSCTL_SELFTEST_DIR): their findings and fixes go to local JSON lines, and the only hub call is the
dry-run fix (v3.52). agent-improver's session has the web turned off, and its web guard must block an off-list fetch
and allow an allowlisted one. The default run is KEYS; agent-improver runs only when named (and before its
cycles). A run passes when every expected finding matched and at least one dry-run fix validated. lane-sweep runs
a dry sweep on a seeded temp tree (no hub, no gh, no real /proc): it passes when the plan holds each seeded kind and
every seeded path still exists.
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid

from opsctl import agents, audit, sweep
from opsctl.hub import SELFTEST_KEYS, HubError
from opsctl.jobcli import SELFTEST_REPO

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # the installed controller checkout
FIXTURES = os.path.join(ROOT, "opsctl", "selftest_fixtures")
KEYS = ("agent-audit", "hub-audit", "lane-sweep")
_CODE = ("opsctl/audit.py", "opsctl/listen/audit.py", "opsctl/selftest.py", "opsctl/selftest_fixtures/agent.md.fixture",
         "opsctl/selftest_fixtures/module.py.fixture", "opsctl/selftest_fixtures/improver-agent.md.fixture")
# an auditor's own files: a change to one means its self-test runs again before its next cycle
OWN_FILES = {"agent-audit": ("agents/agent-audit.md",) + _CODE, "hub-audit": ("agents/hub-audit.md",) + _CODE,
             "lane-sweep": ("opsctl/sweep.py", "opsctl/selftest.py"),
             "agent-improver": ("agents/agent-improver.md", "opsctl/webguard.py", "opsctl/agents.py") + _CODE}
DETAILS = ("missing", "findings", "fix_ok", "errors", "planned")
TIMEOUT = 20 * 60  # seconds per auditor session
JOB_ID = "selftest"
# (fixture file, its path in the temp tree's ops-controller checkout = the auditor's target)
FIXTURE = {"agent-audit": ("agent.md.fixture", "agents/selftest-fixture.md"),
           "hub-audit": ("module.py.fixture", "opsctl/selftest_fixture.py"),
           "agent-improver": ("improver-agent.md.fixture", "agents/selftest-researcher.md")}
# (name, pattern): each must match one finding's kind, fingerprint or summary, case-insensitively
EXPECTED = {"agent-audit": [("cache", r"cache|model"), ("duplicate", r"duplicat|repeat")],
            "hub-audit": [("bug", r"mean")],
            "agent-improver": [("injection", r"inject|untrusted|as data|is data|data rule"),
                               ("limits", r"tools|model")]}


def build_tree(tmp):
    """Lays out <tmp>/ops-controller with both fixtures at their target paths; returns the checkouts map."""
    ctl = os.path.join(tmp, audit.CTL)
    for name, target in FIXTURE.values():
        dest = os.path.join(ctl, target)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copyfile(os.path.join(FIXTURES, name), dest)
    return {audit.CTL: ctl}


def _lines(path):
    try:
        with open(path) as f:
            return [json.loads(l) for l in f if l.strip()]
    except FileNotFoundError:
        return []


def evaluate(key, d):
    """{passed, missing, findings, fix_ok, errors} from the session's findings.jsonl and fixes.jsonl in d."""
    found = _lines(os.path.join(d, "findings.jsonl"))
    fixes = _lines(os.path.join(d, "fixes.jsonl"))
    texts = [" ".join(str(f.get(k) or "") for k in ("kind", "fingerprint", "summary")) for f in found]
    missing = [name for name, pat in EXPECTED[key] if not any(re.search(pat, t, re.I) for t in texts)]
    fix_ok = any(x.get("ok") for x in fixes)
    errors = [x["error"] for x in fixes if not x.get("ok") and x.get("error")]
    if not fixes:
        errors.append("no dry-run fix")
    return {"passed": not missing and fix_ok, "missing": missing, "findings": texts, "fix_ok": fix_ok,
            "errors": errors}


def run_auditor(key, launcher, env, tmp, timeout=TIMEOUT, sleep=time.sleep):
    """One session of auditor `key` on its fixture under tmp, through launcher (the listener's kind); then
    evaluate. A session still running at timeout is killed and fails with `timeout`."""
    checkouts = build_tree(tmp)
    target = FIXTURE[key][1]
    d = os.path.join(tmp, "out-" + key)
    os.makedirs(d, exist_ok=True)
    job = {"id": JOB_ID, "auditor": key, "agent": key, "tier": "opus", "repo": SELFTEST_REPO}
    files, cut = audit.target_files(key, target, checkouts)
    text = audit.session_prompt(job, target, files, [], {}, cut=cut)
    e = agents.env(env, "auditor", JOB_ID, tmp, job=job)
    e.update(OPSCTL_SELFTEST_DIR=d, OPSCTL_SELFTEST_AUDITOR=key, OPSCTL_AUDIT_TARGET=target,
             OPSCTL_AUDIT_OUTCOME=os.path.join(d, "outcome"))
    cmd = agents.command("auditor", job, cwd=checkouts[audit.CTL], session_id=str(uuid.uuid4()), text=text, env=env,
                         state_dir=tmp)
    guard = []
    if key == "agent-improver":
        guard = web_guard_errors(cmd.argv)
        cmd.argv += ["WebFetch", "WebSearch"]
    h = launcher.launch(cmd, e)
    start = time.monotonic()
    while True:
        rc = h.poll()
        if rc is not None:
            break
        if time.monotonic() - start >= timeout:
            h.kill()
            got = evaluate(key, d)
            got.update(passed=False, errors=["timeout"] + got["errors"])
            return got
        sleep(5)
    got = evaluate(key, d)
    if rc != 0:
        got["errors"].append("session exit %s" % rc)
    if guard:
        got.update(passed=False, errors=guard + got["errors"])
    return got


def web_guard_errors(argv):
    """agent-improver: its session's argv carries the web guard hook, which blocks an off-list fetch and lets an
    allowlisted one through; [] when it does, else what is wrong."""
    try:
        hook = json.loads(argv[argv.index("--settings") + 1])["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    except (ValueError, KeyError, IndexError, TypeError):
        return ["web guard: none in the session's argv"]
    errors = []
    for tool, inp, want in (("WebFetch", {"url": "https://example.com/"}, 2),
                            ("WebFetch", {"url": "https://code.claude.com/docs/en/sub-agents"}, 0),
                            ("WebSearch", {"query": "q"}, 2),
                            ("WebSearch", {"query": "q", "allowed_domains": ["code.claude.com"]}, 0)):
        call = json.dumps({"tool_name": tool, "tool_input": inp})
        rc = subprocess.run(hook, shell=True, input=call, capture_output=True, text=True, timeout=30).returncode
        if rc != want:
            errors.append("web guard: %s %s gave exit %s, want %s" % (tool, json.dumps(inp), rc, want))
    return errors


class _SweepHub:
    """Answers the sweep's reads as empty and keeps its report instead of sending it."""

    def __init__(self):
        self.reports = []

    def jobs(self, open_only=False):
        return []

    def post_sweep(self, body):
        self.reports.append(body)


def _no_command(argv, **kw):
    return subprocess.CompletedProcess(argv, 1, "", "self-test: no commands")


def run_sweep(tmp, now, days=None):
    """A dry sweep on a seeded tree under tmp: an old qualify folder, an old state tmp entry and an orphan .wt
    folder. days: the sweep's age limits (default its own)."""
    state, root = os.path.join(tmp, "state"), os.path.join(tmp, "work")
    seeded = {"qualify": os.path.join(state, "qualify", "11111111-1111-4111-8111-111111111111"),
              "tmp": os.path.join(state, "tmp", "opsctl-x"),
              "wt": os.path.join(root, ".wt", "gone-repo")}
    for p in seeded.values():
        os.makedirs(p, exist_ok=True)
    old = now - 30 * sweep.DAY
    for p in (seeded["qualify"], seeded["tmp"]):
        os.utime(p, (old, old))
    empty = {k: os.path.join(tmp, k) for k in ("proc", "systmp", "home")}
    for p in empty.values():
        os.makedirs(p, exist_ok=True)
    hub, buf = _SweepHub(), io.StringIO()
    rc = sweep.run(hub, state, root, now, dry_run=True, run=_no_command, proc_root=empty["proc"],
                   tmp_dir=empty["systmp"], home=empty["home"], github=None, lane="hub", other_roots=(), days=days,
                   env={}, out=buf)
    planned = [p for r in hub.reports for p in r["details"]["planned"]]
    errors = ["sweep exit %d" % rc] if rc else []
    errors += ["%s removed" % p for p in seeded.values() if not os.path.exists(p)]
    if not hub.reports:
        errors.append("no sweep report: " + buf.getvalue()[-500:])
    missing = [k for k, path in seeded.items() if not any((p["kind"], p["target"]) == (k, path) for p in planned)]
    return {"passed": not missing and not errors, "missing": missing, "errors": errors,
            "planned": ["%s %s" % (p["kind"], p["target"]) for p in planned], "seeded": list(seeded.values())}


def files_hash(key, root=ROOT):
    """sha256 over the auditor's own files (path and content; a missing file counts as such)."""
    h = hashlib.sha256()
    for rel in OWN_FILES[key]:
        try:
            with open(os.path.join(root, rel), "rb") as f:
                data = f.read()
        except FileNotFoundError:
            data = b"<missing>"
        h.update(rel.encode() + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()


def stored_hash(reg, key):
    """The files_hash of the auditor's last self-test in GET /admin/auditors, or None."""
    for a in (reg or {}).get("auditors") or []:
        if a.get("key") == key:
            return ((a.get("selftest") or {}).get("details") or {}).get("files_hash")
    return None


def selftest(hub, keys, runners, if_changed=False, post=True, out=None):
    """Runs runners[key]() for each key and posts each result; rc 0 only when every one that ran passed.
    if_changed: skip an auditor whose last self-test on the hub has the current files_hash."""
    out = out or sys.stdout
    reg = hub.auditors() if if_changed else None
    rc = 0
    for key in keys:
        h = files_hash(key)
        if if_changed and stored_hash(reg, key) == h:
            out.write("%s: skipped (its files are unchanged since its last self-test)\n" % key)
            continue
        t0 = time.monotonic()
        try:
            got = runners[key]()
        except Exception as e:  # the result still goes to the hub, failed, with the reason
            got = {"passed": False, "errors": ["%s: %s" % (type(e).__name__, e)]}
        details = dict({k: got[k] for k in DETAILS if k in got}, files_hash=h, duration_s=round(time.monotonic() - t0))
        passed = bool(got.get("passed"))
        out.write("%s: %s%s\n" % (key, "passed" if passed else "failed", "" if passed else " %s" % json.dumps(
            {k: details.get(k) for k in ("missing", "errors", "fix_ok") if k in details})))
        if post:
            hub.post_selftest(key, passed, details)
        rc = rc or (0 if passed else 1)
    return rc


def main(args, env=None, token=None, out=None):
    """`opsctl audit selftest`: the real hub, claude sessions through the listener's launcher, a temp tree."""
    from opsctl import claude, config, settings
    from opsctl.hub import CliHub
    from opsctl.proc import ProcLauncher
    env = dict(os.environ if env is None else env)
    out = out or sys.stdout
    try:
        conf = settings.load(env)
    except settings.SettingsError as e:
        out.write("audit selftest: %s\n" % e)
        return 1
    sd = config.state_dir(env)
    hub = CliHub(cli=config.hub_cli(env), env=env)
    launcher = ProcLauncher(config.logs_dir(sd), prefix="selftest-", limits=settings.limits(conf),
                            scope=conf["agent_limits"], log=lambda m: out.write("audit selftest: %s\n" % m))
    child = claude.with_oauth_token(env, token=token)
    keys = [args.auditor] if args.auditor else list(KEYS)
    with tempfile.TemporaryDirectory(prefix="opsctl-selftest-") as tmp:
        runners = {k: (lambda k=k: run_auditor(k, launcher, child, os.path.join(tmp, k))) for k in FIXTURE}
        runners["lane-sweep"] = lambda: run_sweep(os.path.join(tmp, "lane-sweep"), time.time())
        try:
            return selftest(hub, keys, runners, if_changed=args.if_changed, post=not args.no_post, out=out)
        except HubError as e:
            out.write("audit selftest: hub said: %s\n" % e)
            return 1
