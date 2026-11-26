"""Command line: opsctl run | status | init."""
import argparse
import hashlib
import json
import os
import re
import sys
import time

from opsctl import config, kit, settings, state
from opsctl.localhub import LocalHub
from opsctl.run import Run


def parser():
    p = argparse.ArgumentParser(prog="opsctl", description="ops-hub queue daemon for the new_ai_setup controller")
    sub = p.add_subparsers(dest="cmd", metavar="{setup,listen,watchdog,clean,run,status,init,usage,job}")
    sub.add_parser("setup", help="set up this OS user: lane, logins, units, device (opsctl setup --help)")
    r = sub.add_parser("run", help="poll the queue and run jobs (or one --job-file, or --dry-run)")
    r.add_argument("--job-file", help="run one job from a local JSON file, with no hub")
    r.add_argument("--dry-run", action="store_true", help="show what claim would take, then exit")
    li = sub.add_parser("listen", help="the event-driven listener: start per-event agents for this lane's jobs")
    li.add_argument("--dry-run", action="store_true", help="print what it would start for each job, then exit")
    sub.add_parser("watchdog", help="one pass: mark this lane's stuck jobs stalled (no model)")
    sub.add_parser("clean", help="one pass: remove merged branches, landed worktrees and old logs (no model)")
    sub.add_parser("status", help="current job and last heartbeat, without the hub")
    sub.add_parser("init", help="make the device key (via ops-hub keygen) and print what to register")
    u = sub.add_parser("usage", help="Claude usage as opsctl sees it; near/ok force it by hand; record reads a "
                                     "statusLine JSON on stdin")
    u.add_argument("action", nargs="?", choices=["show", "near", "ok", "record"], default="show")
    u.add_argument("--minutes", type=int, default=60, help="how long `usage near` lasts (default 60)")
    return p


def main(argv):
    token = kit.take_token(os.environ)  # from here on only claude children see it
    if argv and argv[0] == "setup":  # set up this OS user (opsctl/setup.py); install.sh runs the same
        from opsctl import setup
        return setup.main(argv[1:])
    if argv and argv[0] == "job":  # the per-event agents' hub calls (opsctl/jobcli.py)
        from opsctl import jobcli
        return jobcli.main(argv[1:])
    args = parser().parse_args(argv)
    if not args.cmd:
        parser().print_help()
        return 0
    if args.cmd == "init":
        from opsctl import device
        return device.init(config.hub_cli(), dict(os.environ), sys.stdout)
    if args.cmd == "listen":
        from opsctl import listener
        if token:
            os.environ["CLAUDE_CODE_OAUTH_TOKEN"] = token  # the listener takes it back for claude children only
        return listener.main(dry=args.dry_run)
    if args.cmd == "watchdog":
        from opsctl import watchdog
        return watchdog.main()
    if args.cmd == "clean":
        from opsctl import cleaner
        return cleaner.main()
    if args.cmd == "usage":
        return usage_cmd(args, sys.stdin, sys.stdout)
    if args.cmd == "status":
        try:
            conf = settings.load()
        except settings.SettingsError as e:
            print("opsctl: %s" % e)
            conf = settings.DEFAULTS
        from opsctl.setup import user_status
        from opsctl.usage import Usage
        print(user_status())
        sd = config.state_dir()
        print(state.status_text(sd, lane=conf["lane"]))
        print(usage_line(Usage(sd).current(time.time(), conf["usage_threshold_pct"])))
        return 0
    if args.cmd == "run" and args.dry_run:
        from opsctl.hub import CliHub, HubError
        try:
            print(dry_run(CliHub(cli=config.hub_cli(), env=dict(os.environ)), config.kit_root()))
        except HubError as e:
            print("dry run: %s" % e)
            return 1
        return 0
    if args.cmd == "run" and args.job_file:
        from opsctl.proc import ProcLauncher
        sd = config.state_dir()
        return run_job_file(args.job_file, kit_root=config.kit_root(), state_dir=sd,
                            launcher=ProcLauncher(os.path.join(sd, "logs")), stdin=sys.stdin, out=sys.stdout,
                            env=kit.with_oauth_token(os.environ, token=token), canon=kit.gh_canonical)
    if args.cmd == "run":
        return run_daemon(token)
    return 2


def usage_cmd(args, stdin, out, now=None):
    """Local only: the daemon reads the same file and sends the hub's usage flag on its next check."""
    from opsctl import usage
    now = time.time() if now is None else now
    u = usage.Usage(config.state_dir())
    if args.action == "record":
        try:
            data = json.loads(stdin.read() or "null")
        except ValueError:
            data = None
        out.write(usage.summary(u.record_statusline(data, now) if isinstance(data, dict) else {}) + "\n")
        return 0
    if args.action == "near":
        if not 1 <= args.minutes <= 1440:
            out.write("--minutes must be 1-1440\n")
            return 2
        u.force_near(now, args.minutes)
    elif args.action == "ok":
        u.clear(now)
    try:
        threshold = settings.load()["usage_threshold_pct"]
    except settings.SettingsError as e:
        out.write("opsctl: %s\n" % e)
        threshold = settings.DEFAULTS["usage_threshold_pct"]
    out.write(usage_line(u.current(now, threshold)) + "\n")
    return 0


def usage_line(cur):
    if cur is None:
        return "usage: unreadable usage file"
    if cur["state"] == "near_limit":
        from opsctl.usage import utc
        return "usage: near_limit until %s (%s); claims pause" % (utc(cur["until"]), cur["why"])
    return "usage: ok"


def run_factory(conf, kit_root, rd, launcher, hub, child):
    """Makes each job's Run, with the settings' GitHub account map (no fallback to another account)."""
    from opsctl.accounts import GitHub

    def make(job):
        r = Run(job, kit_root=kit_root, runs_dir=rd, launcher=launcher, hub=hub, env=child, canon=kit.gh_canonical)
        r.github = GitHub(conf["github"], child)
        return r
    return make


def run_daemon(token=None):
    """The queue loop until SIGTERM or Ctrl-C; then the current run is stopped and its lease left to expire."""
    import signal
    from opsctl.daemon import Daemon
    from opsctl.hub import CliHub
    from opsctl.outbox import Outbox
    from opsctl.proc import ProcLauncher
    from opsctl.daemon import acquire_lock
    try:
        conf = settings.load()
    except settings.SettingsError as e:
        print("opsctl: %s" % e)
        return 1
    sd, kit_root = config.state_dir(), config.kit_root()
    lock = acquire_lock(sd)
    if lock is None:
        print("opsctl: another opsctl run is using %s" % sd)
        return 1
    hub = CliHub(cli=config.hub_cli(), env=dict(os.environ), outbox=Outbox(os.path.join(sd, "outbox")))
    rd, launcher = kit.runs_dir(kit_root), ProcLauncher(os.path.join(sd, "logs"))
    child = kit.with_oauth_token(os.environ, token=token)
    d = Daemon(hub, run_factory(conf, kit_root, rd, launcher, hub, child), sd)
    d.lane = conf["lane"]
    from opsctl.usage import Usage
    d.usage, d.usage_threshold = Usage(sd, logs_dir=os.path.join(sd, "logs")), conf["usage_threshold_pct"]
    stop = []
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.append(1))
    print("opsctl: polling the queue (lane %s, kit %s, state %s)" % (conf["lane"] or "any", kit_root, sd), flush=True)
    try:
        while not stop:
            d.tick(time.time())
            time.sleep(1)
    finally:
        d.shutdown("opsctl stopped")
    return 0


BUSY = {"claimed", "questions", "running"}  # these block claim for the same repo+path; review does not


def dry_run(hub, kit_root):
    """What claim would take, from GET /jobs only. The hub's order is used (contract v1 has no created_at)."""
    jobs = [j for j in (hub.list_jobs() or []) if isinstance(j, dict)]
    busy = {(j.get("repo"), j.get("path")) for j in jobs if j.get("state") in BUSY}
    ready = [j for j in jobs if j.get("state") == "ready" and (j.get("repo"), j.get("path")) not in busy]
    if any("created_at" in j for j in ready):
        ready.sort(key=lambda j: str(j.get("created_at") or ""))
    if not ready:
        return "nothing to claim"
    j = ready[0]
    try:
        proj, sub = kit.map_project(kit_root, j.get("repo"), j.get("path"), canon=kit.gh_canonical)
        where = "project %s%s" % (proj, " (in %s)" % sub if sub else "")
    except kit.KitError as e:
        where = "cannot run here: %s" % e
    return "would claim: %s \"%s\" %s path=%s\n  -> %s" % (j.get("id"), j.get("title") or "", j.get("repo"),
                                                         j.get("path") or "", where)


def run_job_file(path, kit_root, state_dir, launcher, stdin, out, sleep=time.sleep, env=None, clock=time.time,
                 canon=None):
    """Run one job from a local JSON file with no hub. Exit 0 when it ends done, 1 otherwise."""
    with open(path) as f:
        job = json.load(f)
    if not isinstance(job, dict) or not job.get("prompt") or not job.get("repo"):
        out.write("job file needs at least repo and prompt\n")
        return 2
    job.setdefault("id", "local-" + hashlib.sha256(job["prompt"].encode()).hexdigest()[:8])
    job["id"] = str(job["id"])
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", job["id"]):
        out.write("job id must be letters, digits, '.', '_' or '-'\n")
        return 2
    job.setdefault("path", "")
    hub = LocalHub(state_dir, stdin, out)
    r = Run(job, kit_root=kit_root, runs_dir=kit.runs_dir(kit_root), launcher=launcher, hub=hub, env=env,
            canon=canon)
    r.start(clock())
    while r.outcome is None:
        r.tick(clock())
        state.update(state_dir, run=r.state())
        if r.outcome is None and r.waiting_answer:
            if hub.unanswered:
                r.fail("no answer on stdin to: %s" % hub.unanswered[0])
            else:
                r.feed_answers(hub.renew(job["id"])["questions"])
        if r.outcome is None:
            sleep(1)
    kind, pr, note = r.outcome
    result = "done" if kind == "done" else "failed"
    hub.complete(job["id"], result, pr, note)
    state.update(state_dir, run=None, last_result={"job_id": job["id"], "result": result, "pr_url": pr, "note": note})
    return 0 if result == "done" else 1
