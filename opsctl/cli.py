"""Command line: opsctl setup | listen | watchdog | clean | sweep | audit | taskmaster | update | job | project | research | web | console | concierge |
connections | browser | ui-lib | status | doctor | init | usage | docs."""
import argparse
import json
import os
import sys
import time

from opsctl import claude, config, settings, state
from opsctl.hub import SELFTEST_KEYS

GONE = ("opsctl run (the old controller loop) is gone: coding jobs run through `opsctl listen` (the opsctl-listen "
        "unit). Re-create an old queue job as a coding job on the website.")


def parser():
    p = argparse.ArgumentParser(prog="opsctl", description="the PC side of the event-driven coding setup")
    sub = p.add_subparsers(dest="cmd",
                           metavar="{setup,listen,watchdog,clean,sweep,audit,taskmaster,update,project,research,web,console,connections,browser,ui-lib,status,doctor,init,usage,docs,job,planner-token}")
    sub.add_parser("setup", help="set up this OS user: lane, logins, units, device (opsctl setup --help)")
    li = sub.add_parser("listen", help="the event-driven listener: start per-event agents for this lane's jobs")
    li.add_argument("--dry-run", action="store_true", help="print what it would start for each job, then exit")
    sub.add_parser("watchdog", help="one pass: mark this lane's stuck jobs stalled (no model)")
    sub.add_parser("clean", help="one pass: remove merged branches, landed worktrees and old logs (no model)")
    sw = sub.add_parser("sweep", help="one pass: remove old job folders, GitHub leftovers and leftover processes of "
                                      "finished jobs, then report to the hub (no model)")
    sw.add_argument("--dry-run", action="store_true", help="plan and report only; remove and stop nothing")
    sw.add_argument("--command-id", help="the hub sweep command this run answers")
    au = sub.add_parser("audit", help="the auditors: `audit selftest` checks each still finds known defects")
    ausub = au.add_subparsers(dest="audit_cmd", required=True)
    se = ausub.add_parser("selftest", help="run agent-audit and hub-audit on seeded fixtures (two Claude sessions, "
                                           "spawn-fix as a dry run) and lane-sweep's dry run on a temp tree; post "
                                           "pass or fail per auditor to the hub (exit 1 when one failed)")
    se.add_argument("--auditor", choices=SELFTEST_KEYS, help="only this one (default all)")
    se.add_argument("--if-changed", action="store_true",
                    help="skip an auditor whose own files are unchanged since its last self-test on the hub")
    se.add_argument("--no-post", action="store_true", help="print the results; post nothing to the hub")
    tm = sub.add_parser("taskmaster", help="read-only: the end-to-end checks of this lane's finished jobs")
    tmsub = tm.add_subparsers(dest="taskmaster_cmd", required=True)
    tmsub.add_parser("list", help="each check: state, outcome, job, title, reason")
    dr = tmsub.add_parser("dry-run", help="what the listener would do with a finished job: the facts code finds and the "
                                          "Taskmaster's prompt; starts and writes nothing")
    dr.add_argument("--job", required=True, help="the hub job id")
    up = sub.add_parser("update", help="one pass: pull every repo (--ff-only), re-run installers, restart, check, "
                                       "roll back what fails, report (no model; docs/update.md)")
    up.add_argument("--dry-run", action="store_true", help="print each step it would take and change nothing")
    up.add_argument("--force", action="store_true", help="re-run the installers even when nothing moved")
    up.add_argument("--trigger", choices=["manual", "timer", "command", "merge"], default="manual")
    up.add_argument("--command-id", help="the hub command this pass answers (else $STATE/update/pending.json)")
    up.add_argument("--merge-job", help="the merged hub job this pass answers: trigger merge, its repos only (from "
                                        "$STATE/update/merge.json unless --repo is given), result posted to the job")
    up.add_argument("--repo", action="append", metavar="OWNER/REPO",
                    help="only the checkouts whose origin is this repo (repeatable)")
    up.add_argument("--phase", choices=["post"], help=argparse.SUPPRESS)  # the re-exec after a self-update
    up.add_argument("--state-file", help=argparse.SUPPRESS)
    st = sub.add_parser("status", help="read-only, under 2 s: this user's setup, listener unit, slots (repo, pid "
                                       "liveness), live builders, last update, dropped reports, controller HEAD")
    st.add_argument("--json", action="store_true", help="one JSON document instead of text")
    st.add_argument("--hub", action="store_true", help="also make one read-only GET of the hub's jobs")
    sub.add_parser("doctor", help="read-only: which parts of the stack do not start at boot, with the fix for each "
                                  "(exit 1 when one does not)")
    sub.add_parser("init", help="make the device key (via ops-hub keygen) and print what to register")
    u = sub.add_parser("usage", help="Claude usage as opsctl sees it; near/ok force it by hand; record reads a "
                                     "statusLine JSON on stdin")
    u.add_argument("action", nargs="?", choices=["show", "near", "ok", "record"], default="show")
    u.add_argument("--minutes", type=int, default=60, help="how long `usage near` lasts (default 60)")
    d = sub.add_parser("docs", help="read-only: print the hub guide, the command reference, ops-hub's API doc or the procedures "
                                    "of the PM, DevOps, the Builder, the project planner or the Job-planner")
    d.add_argument("page", nargs="?", choices=["guide", "opsctl", "pm", "devops", "api", "builder", "planner", "job-planner"], default="guide", help="default guide")
    return p


def main(argv):
    token = claude.take_token(os.environ)  # from here on only claude children see it
    if argv and argv[0] == "run":
        print(GONE)
        return 2
    if argv and argv[0] == "setup":  # set up this OS user (opsctl/setup.py); install.sh runs the same
        from opsctl import setup
        return setup.main(argv[1:])
    if argv and argv[0] == "job":  # the per-event agents' hub calls (opsctl/jobcli.py)
        from opsctl import jobcli
        return jobcli.main(argv[1:])
    if argv and argv[0] == "project":  # a project agent's doc and sections calls (opsctl/projectcli.py)
        from opsctl import projectcli
        return projectcli.main(argv[1:])
    if argv and argv[0] == "pm":  # the project manager's commands (opsctl/pmcli.py)
        from opsctl import pmcli
        return pmcli.main(argv[1:])
    if argv and argv[0] == "research":  # a managed project's saved findings (opsctl/research.py)
        from opsctl import research
        return research.main(argv[1:])
    if argv and argv[0] == "web":  # a page's text or screenshot (opsctl/web.py)
        from opsctl import web
        return web.main(argv[1:])
    if argv and argv[0] == "connections":  # this device's logins and OAuth connections (opsctl/connections.py)
        from opsctl import connections
        return connections.main(argv[1:], token=token)
    if argv and argv[0] == "claude-login":  # a sign-in the owner started on the site (opsctl/claude_login.py)
        from opsctl import claude_login
        return claude_login.main(argv[1:])
    if argv and argv[0] == "credential-receive":  # a credential the owner sends from the site (opsctl/credential.py)
        from opsctl import credential
        return credential.main(argv[1:])
    if argv and argv[0] == "branch-repair":  # a branch move the owner approved on the site (opsctl/branch_repair.py)
        from opsctl import branch_repair
        return branch_repair.main(argv[1:])
    if argv and argv[0] == "ui-lib":  # the UI reference library (opsctl/uilib)
        from opsctl.uilib import cli as uilib
        return uilib.main(argv[1:])
    if argv and argv[0] == "browser":  # the owner's Chrome profile for Devops (opsctl/browser.py)
        from opsctl import browser
        return browser.main(argv[1:])
    if argv and argv[0] == "console":  # the lane console's job board (opsctl/console_cli.py)
        from opsctl import console_cli
        return console_cli.main(argv[1:])
    if argv and argv[0] == "concierge":  # the Concierge's commands in every lane (opsctl/concierge_cli.py)
        from opsctl import concierge_cli
        return concierge_cli.main(argv[1:])
    if argv[:2] == ["planner-token", "set"]:  # the website's Access service token, into this user's keyring
        return planner_token_set(sys.stdin, sys.stdout)
    args = parser().parse_args(argv)
    if not args.cmd:
        parser().print_help()
        return 0
    if args.cmd == "docs":
        from opsctl import hubdocs
        return hubdocs.main(args.page, sys.stdout, sys.stderr)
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
    if args.cmd == "sweep":
        from opsctl import sweep
        return sweep.main(args)
    if args.cmd == "audit":
        from opsctl import selftest
        return selftest.main(args, token=token)
    if args.cmd == "taskmaster":
        from opsctl import ci
        from opsctl.accounts import GitHub
        from opsctl.hub import CliHub
        env, conf = dict(os.environ), settings.load()
        return taskmaster_cmd(args, sys.stdout, CliHub(cli=config.hub_cli(env), env=env),
                              ci.Gh(GitHub(conf["github"], env), env), env, config.state_dir(env), conf["lane"],
                              owner=conf["github"]["default"])
    if args.cmd == "update":
        from opsctl import updater
        return updater.main(args)
    if args.cmd == "usage":
        return usage_cmd(args, sys.stdin, sys.stdout)
    if args.cmd == "status":
        return status_cmd(args, sys.stdout)
    if args.cmd == "doctor":
        from opsctl import autostart
        return autostart.main(sys.stdout)
    return 2


def taskmaster_cmd(args, out, hub, gh, env, state_dir, lane, owner=None, **where):
    """`opsctl taskmaster list|dry-run`: reads only."""
    from opsctl import agents, checks
    from opsctl.hub import HubError
    try:
        if args.taskmaster_cmd == "list":
            rows = hub.checks()
            for c in rows:
                out.write("%s %s%s %s: %s\n" % (c["job_id"], c["state"], " " + c["outcome"] if c["outcome"] else "",
                                               agents._one(c["job_title"], 100), agents._one(c["reason"]) or "-"))
            out.write("" if rows else "no checks\n")
            return 0
        job = hub.job(args.job)
        if job is None:
            raise HubError("no such job in lane %s: %s" % (lane, args.job))
        prs, project = checks.scope(hub, job, lambda j: claude.job_repos(j, owner))
        try:
            current = hub.job_check(args.job)["current"]
        except HubError as e:
            if e.status != 404:
                raise
            current = None
            out.write("this hub has no checks yet (before contract v3.97)\n")
    except HubError as e:
        out.write("opsctl taskmaster: %s\n" % e)
        return 1
    now = time.time()
    f = checks.facts(prs, gh, env, state_dir, lane, repo=job.get("repo"), **where)
    act, why = checks.decide(f, current["queued_at"] if current else now, now)
    out.write("%s: %s\n\n%s" % ({"release": "would wait", "settle": "would settle as cannot_verify",
                                "run": "would start the Taskmaster"}[act], why,
                               agents.prompt("taskmaster", job, extra=checks.text(f, project))))
    return 0


def status_cmd(args, out):
    """Read-only and always rc 0 (updater.check_listener treats rc 0 as healthy). See opsctl/status.py."""
    from opsctl import hub as hubmod, status
    env = dict(os.environ)
    errors = []
    try:
        conf = settings.load()
    except settings.SettingsError as e:
        conf = settings.DEFAULTS
        errors.append(str(e))
    sd = config.state_dir()
    from opsctl.setup import user_status
    # both are bounded by their own 1.5 s deadline; run side by side so the whole command stays under 2 s
    d, who = status.par([lambda: status.gather(sd, env, lane=conf["lane"]),
                         lambda: user_status(deadline=1.5) if not args.json else None], 10)
    if d is None:  # gather never raises; this is a belt for a thread that died
        d = {"listener": {"unit": "unknown", "state": "unknown", "saved_at": None}, "slots": [], "aux": [],
             "builders_live": [], "update": {"status": None, "finished_at": None, "skipped": 0, "instances": [],
                                             "differs": False},
             "outbox": {"pending": 0, "dropped": 0, "dropped_last": None},
             "controller": {"path": config.HERE, "head": None, "branch": None}, "autostart": None, "hub": None,
             "errors": ["status could not be gathered"]}
    if args.hub:
        d["hub"] = status.hub_view(hubmod.CliHub(cli=config.hub_cli(env), env=env, outbox=None, timeout=5))
    d["errors"] = errors + d["errors"]
    if args.json:
        out.write(status.as_json(d) + "\n")
        return 0
    from opsctl.updater import status_line
    from opsctl.usage import Usage
    for e in errors:
        out.write("opsctl: %s\n" % e)
    d["errors"] = d["errors"][len(errors):]
    out.write((who or "user: unknown") + "\n")
    out.write(state.status_text(sd, lane=conf["lane"], job_lines=status.job_lines(d)) + "\n")
    try:
        out.write(usage_line(Usage(sd).current(time.time(), conf["usage_threshold_pct"])) + "\n")
    except Exception:  # noqa: BLE001
        out.write("usage: unknown\n")
    out.write(status_line(sd) + "\n")
    out.write(status.text(d) + "\n")
    return 0


def planner_token_set(stdin, out, env=None):
    """Two lines on stdin (client id, client secret), or hidden prompts on a terminal. Never argv, never echoed."""
    import getpass
    from opsctl import attachments
    if stdin.isatty():
        cid, secret = input("Access client id: ").strip(), getpass.getpass("Access client secret (hidden): ").strip()
    else:
        cid, secret = (stdin.readline().strip(), stdin.readline().strip())
    if not cid or not secret:
        out.write("opsctl planner-token set: need the client id and the client secret (two lines on stdin)\n")
        return 2
    err = attachments.store_creds(cid, secret)
    out.write("opsctl planner-token set: %s\n" % (err or "stored in the keyring"))
    return 1 if err else 0


def usage_cmd(args, stdin, out, now=None):
    """Local only: the listener reads the same file and sends the hub's usage flag on its next check."""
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
