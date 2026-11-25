"""Command line: opsctl run | status | init."""
import argparse


def parser():
    p = argparse.ArgumentParser(prog="opsctl", description="ops-hub queue daemon for the new_ai_setup controller")
    sub = p.add_subparsers(dest="cmd", metavar="{run,status,init}")
    r = sub.add_parser("run", help="poll the queue and run jobs (or one --job-file, or --dry-run)")
    r.add_argument("--job-file", help="run one job from a local JSON file, with no hub")
    r.add_argument("--dry-run", action="store_true", help="show what claim would take, then exit")
    sub.add_parser("status", help="current job and last heartbeat, without the hub")
    sub.add_parser("init", help="make the device key (via ops-hub keygen) and print what to register")
    return p


def main(argv):
    args = parser().parse_args(argv)
    if not args.cmd:
        parser().print_help()
        return 0
    raise SystemExit("opsctl %s: not built yet" % args.cmd)


def run_job_file(path, kit_root, state_dir, launcher, stdin, out, sleep, env):
    raise NotImplementedError
