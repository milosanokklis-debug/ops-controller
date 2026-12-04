#!/usr/bin/env python3
"""tdd-check.py <red-sha> --tests <f1,f2,...> [--run "<cmd>"]

Mechanical red/lock check for a TDD step (builder flow), run in the current git work tree:
  (a) every file changed by the red commit is in the tests list;
  (b) with --run, the command exits non-zero in a temporary detached worktree at the red sha (removed after);
  (c) the tests are unchanged since red: git diff --quiet <red>..HEAD -- <tests>.
Prints `ok`, or one `FAIL <reason>` line per failed check. Exit 0 ok, 1 on a failed check, 2 on usage errors.
Standard library only.
"""
import os, shutil, subprocess, sys, tempfile

USAGE = "usage: tdd-check.py <red-sha> --tests <f1,f2,...> [--run \"<cmd>\"]"


def usage(msg=None):
    if msg: sys.stderr.write("tdd-check: %s\n" % msg)
    sys.stderr.write(USAGE + "\n")
    sys.exit(2)


def git(*args, cwd=None):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def main(argv):
    red, tests, run = None, None, None
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--tests", "--run"):
            if i + 1 >= len(argv): usage("%s needs a value" % a)
            if a == "--tests": tests = argv[i + 1]
            else: run = argv[i + 1]
            i += 2; continue
        if a.startswith("--tests="): tests = a.split("=", 1)[1]
        elif a.startswith("--run="): run = a.split("=", 1)[1]
        elif a.startswith("-"): usage("unknown option %s" % a)
        elif red is None: red = a
        else: usage("unexpected argument %s" % a)
        i += 1
    if not red: usage("no red sha")
    if tests is None: usage("no --tests")
    tlist = [t.strip() for t in tests.split(",") if t.strip()]
    if not tlist: usage("--tests is empty")
    r = git("rev-parse", "--verify", "-q", red + "^{commit}")
    if r.returncode != 0: usage("bad sha: %s" % red)
    sha = r.stdout.strip()
    top = git("rev-parse", "--show-toplevel").stdout.strip() or "."

    fails = []
    # (a) the red commit changes only test files
    r = git("diff-tree", "--root", "--no-commit-id", "--name-only", "-r", sha, cwd=top)
    if r.returncode != 0:
        fails.append("could not list the files of red commit %s" % sha[:12])
    else:
        extra = [f for f in r.stdout.splitlines() if f and f not in tlist]
        for f in extra:
            fails.append("red commit %s changes non-test file %s" % (sha[:12], f))
    # (b) the tests fail at red
    if run is not None:
        tmp = tempfile.mkdtemp(prefix="tdd-check.")
        wt = os.path.join(tmp, "red")
        try:
            r = git("worktree", "add", "-q", "--detach", wt, sha, cwd=top)
            if r.returncode != 0:
                fails.append("could not create a worktree at red %s: %s" % (sha[:12], r.stderr.strip()))
            else:
                p = subprocess.run(run, shell=True, cwd=wt, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if p.returncode == 0:
                    fails.append("tests did not fail at red %s (%s exited 0)" % (sha[:12], run))
        finally:
            git("worktree", "remove", "--force", wt, cwd=top)
            shutil.rmtree(tmp, ignore_errors=True)
            git("worktree", "prune", cwd=top)
    # (c) the tests are locked since red
    r = git("diff", "--quiet", "%s..HEAD" % sha, "--", *tlist, cwd=top)
    if r.returncode == 1:
        fails.append("tests changed since red %s" % sha[:12])
    elif r.returncode != 0:
        fails.append("could not diff the tests since red %s: %s" % (sha[:12], r.stderr.strip()))

    if fails:
        for f in fails: print("FAIL " + f)
        return 1
    print("ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
