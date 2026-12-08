#!/usr/bin/env python3
"""Print token usage and estimated list-price cost from the usage log written by usage-log.py."""
import argparse
import datetime
import json
import os
import subprocess
import sys

# $/MTok: input, output, cache write, cache read (same table as cmd_usage in agent-kit.sh)
PRICE = {"opus": (5, 25, 6.25, 0.5), "sonnet": (3, 15, 3.75, 0.3), "haiku": (1, 5, 1.25, 0.1)}
# record fields in column order; matches PRICE order
KEYS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def git(cwd, *args):
    try:
        r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def usage_file(cwd):
    # same lookup as usage-log.py: KIT_USAGE_DIR, else <git common dir>/agent-kit/usage
    d = os.environ.get("KIT_USAGE_DIR")
    if not d:
        gcd = git(cwd, "rev-parse", "--git-common-dir")
        if not gcd:
            return None
        d = os.path.join(os.path.abspath(os.path.join(cwd, gcd)), "agent-kit", "usage")
    return os.path.join(d, "usage.jsonl")


def date_arg(s):
    try:
        if datetime.date.fromisoformat(s).isoformat() == s:
            return s
    except ValueError:
        pass
    raise argparse.ArgumentTypeError("not a YYYY-MM-DD date: %s" % s)


def family(model):
    return next((f for f in PRICE if f in model), None)


def num(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else 0


def cost(fam, tokens):
    if not fam:
        return 0.0
    return sum(n * p for n, p in zip(tokens, PRICE[fam])) / 1e6


def load(path, since):
    recs = []
    with open(path, errors="ignore") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict):
                continue
            if since and str(r.get("ts", ""))[:10] < since:
                continue
            recs.append(r)
    return recs


def add(acc, tokens, c):
    for i, n in enumerate(tokens):
        acc[i] += n
    acc[4] += c


def show(title, rows):
    print(f"\n{title:<34}{'input':>11}{'output':>11}{'cache wr':>13}{'cache rd':>14}{'est $':>10}")
    for name, acc in sorted(rows.items(), key=lambda kv: (-kv[1][4], kv[0])):
        print(f"{name:<34}{acc[0]:>11}{acc[1]:>11}{acc[2]:>13}{acc[3]:>14}{acc[4]:>10.2f}")


def report(recs, since):
    tables = {"model": {}, "agent type": {}, "task": {}}
    total = [0, 0, 0, 0, 0.0]
    for r in recs:
        tokens = [num(r.get(k)) for k in KEYS]
        model = str(r.get("model") or "unknown")
        fam = family(model)
        c = cost(fam, tokens)
        keys = {
            "model": fam or model,
            "agent type": str(r.get("agent_type") or "unknown"),
            "task": str(r.get("task") or "-"),
        }
        for title, key in keys.items():
            add(tables[title].setdefault(key, [0, 0, 0, 0, 0.0]), tokens, c)
        add(total, tokens, c)
    for title in ("model", "agent type", "task"):
        show(title, tables[title])
    print(f"\n{'total':<34}{total[0]:>11}{total[1]:>11}{total[2]:>13}{total[3]:>14}{total[4]:>10.2f}")
    span = ", since %s" % since if since else ""
    print(f"\nest $ is an estimate at list prices per MTok{span}, not a bill; models outside opus/sonnet/haiku cost 0")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Token usage and estimated list-price cost from the kit usage log.")
    ap.add_argument("--since", type=date_arg, metavar="YYYY-MM-DD", help="only records on or after this UTC date")
    ap.add_argument("--file", metavar="PATH", help="usage.jsonl to read (default: this repo's agent-kit usage log)")
    args = ap.parse_args(argv)
    if args.file and not os.path.exists(args.file):
        print(f"no usage file at {args.file}", file=sys.stderr)
        return 1
    path = args.file or usage_file(os.getcwd())
    if not path or not os.path.exists(path):
        print("no usage recorded yet")
        return 0
    try:
        recs = load(path, args.since)
    except OSError as e:
        print(f"cannot read {path}: {e}", file=sys.stderr)
        return 1
    if not recs:
        print("no usage recorded yet")
        return 0
    report(recs, args.since)
    return 0


if __name__ == "__main__":
    sys.exit(main())
