#!/usr/bin/env python3
"""Dependency wake: wake waiters whose `after:<slug>[,<slug>]` blocker is satisfied. Stdlib only."""
import argparse, contextlib, glob, json, os, subprocess, sys, tempfile, time
from datetime import datetime, timezone

GO = "ctl {w} DECISION go after={deps}"
STOP_WAIT = "ctl {w} DECISION stop-wait reason={dep}-{why}"
DONE = ("done", "landed")


def now(): return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load(rd, slug):
    try:
        with open(os.path.join(rd, slug + ".json")) as f: d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError): return None


def save(rd, slug, r):
    fd, tmp = tempfile.mkstemp(dir=rd, prefix=".tmp-")
    with os.fdopen(fd, "w") as f: json.dump(r, f, indent=1)
    os.replace(tmp, os.path.join(rd, slug + ".json"))


@contextlib.contextmanager
def lock(rd):
    """Yield True when the lock is held, False if busy (caller skips; next tick retries)."""
    p = os.path.join(rd, ".lock")
    for _ in range(25):
        try: os.mkdir(p); break
        except FileExistsError:
            try:
                if time.time() - os.stat(p).st_mtime > 120:
                    g = "%s.stale-%d" % (p, os.getpid())
                    os.rename(p, g)  # atomic: only one waiter wins the stale lock
                    os.rmdir(g); continue  # stale: retake
            except OSError: pass  # lost the race: treat as busy
            time.sleep(0.2)
    else:
        print("wake: lock busy: " + p, file=sys.stderr)
        yield False; return
    try: yield True
    finally: os.rmdir(p)


def deps_of(r):
    b = r.get("blocker")
    if r.get("state") == "blocked" and isinstance(b, str) and b.startswith("after:"):
        return [d for d in b[6:].split(",") if d]
    return []


def pr_state(pr, project):
    try:
        p = subprocess.run(["gh", "pr", "view", str(pr), "--json", "state"], cwd=project,
                           capture_output=True, text=True, timeout=30)
        return (json.loads(p.stdout).get("state") or "").upper() if p.returncode == 0 else ""
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired): return ""


def dep_status(rd, dep, project):  # done | stopped | missing | closed | pending
    if os.path.basename(dep) != dep: return "missing"
    r = load(rd, dep)
    if r is None: return "missing"
    if r.get("state") in DONE or r.get("landed"): return "done"
    if r.get("state") == "stopped": return "stopped"
    if project and r.get("pr"):
        s = pr_state(r["pr"], project)
        if s == "MERGED": return "done"
        if s == "CLOSED": return "closed"
    return "pending"


def check(rd, slug, project):
    """Wake one waiter if its wait is decided. """
    r = load(rd, slug)
    deps = deps_of(r) if r else []
    if not deps: return
    st = {d: "pending" if d == slug else dep_status(rd, d, project) for d in deps}
    bad = next((d for d in deps if st[d] not in ("done", "pending")), None)
    if bad: dec, line = "stop-wait", STOP_WAIT.format(w=slug, dep=bad, why=st[bad])
    elif all(s == "done" for s in st.values()): dec, line = "go", GO.format(w=slug, deps=",".join(deps))
    else: return
    with lock(rd) as ok:
        if not ok: return
        r = load(rd, slug)  # re-read: another waker may have fired first
        if not r or deps_of(r) != deps: return
        ts = now()
        with open(os.path.join(rd, slug + ".inbox.md"), "a") as f: f.write("- %s %s\n" % (ts, line))
        r["wake"] = {"wait": r["blocker"], "decision": dec, "line": line, "at": ts}
        r["blocker"] = None
        save(rd, slug, r)


def waiters(rd):
    for p in sorted(glob.glob(os.path.join(rd, "*.json"))):
        slug = os.path.basename(p)[:-5]
        r = load(rd, slug)
        if r and deps_of(r): yield slug, deps_of(r)


def cmd_fire(a):
    for w, deps in list(waiters(a.rundir)):
        if a.slug in deps: check(a.rundir, w, a.project)


def cmd_sweep(a):
    for w, _ in list(waiters(a.rundir)): check(a.rundir, w, a.project)


def cmd_waits(a):
    for w, deps in waiters(a.rundir): print("%s waits on %s" % (w, ",".join(deps)))


def cmd_await(a):
    r = load(a.rundir, a.slug)
    deps = deps_of(r) if r else []
    if not deps: return 2
    snap = r["blocker"]
    w0 = r.get("wake")
    at0 = w0.get("at") if isinstance(w0, dict) else None
    start = last = time.monotonic()
    while True:
        r = load(a.rundir, a.slug) or {}
        w = r.get("wake")
        if isinstance(w, dict) and w.get("wait") == snap and w.get("at") != at0 and r.get("blocker") != snap:
            print(w.get("line", "")); return 0
        if r.get("blocker") != snap: return 3
        t = time.monotonic()
        if t - start >= a.max:
            print("re-arm: run await again"); return 4
        if t - last >= 60:
            last = t; check(a.rundir, a.slug, a.project); continue
        time.sleep(min(a.interval, max(0.0, a.max - (t - start))))


def main():
    p = argparse.ArgumentParser(prog="wake.py")
    s = p.add_subparsers(dest="cmd", required=True)
    for name, fn in (("fire", cmd_fire), ("sweep", cmd_sweep), ("await", cmd_await), ("waits", cmd_waits)):
        q = s.add_parser(name); q.set_defaults(fn=fn); q.add_argument("rundir")
        if name in ("fire", "await"): q.add_argument("slug")
        if name != "waits": q.add_argument("--project")
        if name == "await":
            q.add_argument("--interval", type=float, default=5)
            q.add_argument("--max", type=float, default=21600)
    a = p.parse_args()
    return a.fn(a) or 0


if __name__ == "__main__": sys.exit(main())
