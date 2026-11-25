"""`opsctl clean`: one pass, no model (a systemd timer runs it daily at 04:00).

Under <work_root>/<owner>/<repo> it removes landed job worktrees (<owner>/.wt/<repo>/<job id>) and their Claude
session folders, branches merged into origin's default branch (local and remote), and the branches of jobs that
are done or dead. Unmerged ops/ branches with no commit for 14 days are removed too. Any branch that is not an
ancestor of the default is first tagged deleted/<branch>/<YYYY-MM-DD> on origin, and removed only once that tag is
there. The default branch and the branches of open jobs are never touched.

It changes no branch or worktree while any job of the lane is building or this device holds a job, or when the hub
cannot say. Agent logs of finished runs older than 7 days are removed either way. What it cannot remove goes to the
board: one v3 draft job "cleaner: could not clean" per day with the devops flag set.
"""
import glob
import os
import re
import subprocess
import sys
import time

from opsctl import state
from opsctl.hub import HubError

STALE_DAYS = 14
LOG_DAYS = 7
OPEN = {"draft", "qualifying", "needs_answers", "awaiting_approval", "approved", "building", "review"}
FINAL = {"done", "dead"}


def session_dir_name(path):
    """The folder Claude Code keeps a cwd's sessions in under ~/.claude/projects."""
    return re.sub(r"[^A-Za-z0-9-]", "-", os.path.abspath(path))


class Cleaner:
    def __init__(self, hub, state_dir, work_root, now, out, claude_projects, run=subprocess.run):
        self.hub, self.sd, self.root, self.now, self.out = hub, state_dir, work_root, now, out
        self.projects, self.run = claude_projects, run
        self.failed = []
        self.today = time.strftime("%Y-%m-%d", time.gmtime(now))

    def say(self, s):
        self.out.write("clean: %s\n" % s)

    def git(self, cwd, *args):
        try:
            p = self.run(["git", *args], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                         timeout=300, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
        except (OSError, subprocess.SubprocessError) as e:
            return 1, "", str(e)
        return p.returncode, (p.stdout or "").strip(), " ".join((p.stderr or "").split())[:300]

    def ok(self, cwd, *args):
        return self.git(cwd, *args)[0] == 0

    # ---- one clone
    def default_branch(self, clone):
        rc, ref, _ = self.git(clone, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
        if rc == 0 and ref.startswith("origin/"):
            return ref[len("origin/"):]
        for b in ("main", "master"):
            if self.ok(clone, "rev-parse", "--verify", "-q", "refs/remotes/origin/" + b):
                return b
        return None

    def worktrees(self, clone):
        """{branch: path} of the clone's job worktrees."""
        rc, text, _ = self.git(clone, "worktree", "list", "--porcelain")
        out, path = {}, None
        for line in text.splitlines():
            if line.startswith("worktree "):
                path = line[len("worktree "):]
            elif line.startswith("branch refs/heads/") and path and os.path.abspath(path) != os.path.abspath(clone):
                out[line[len("branch refs/heads/"):]] = path
        return out

    def tag_tip(self, clone, branch, tip):
        """Tag the tip on origin; True once origin has the tag at that commit."""
        tag = "deleted/%s/%s" % (branch, self.today)
        if not self.ok(clone, "rev-parse", "--verify", "-q", "refs/tags/" + tag):
            if not self.ok(clone, "tag", tag, tip):
                return False
        self.git(clone, "push", "-q", "origin", "refs/tags/%s" % tag)
        rc, remote, _ = self.git(clone, "ls-remote", "origin", "refs/tags/%s" % tag)
        return rc == 0 and remote.split()[:1] == [tip]

    def remove(self, clone, branch, wt, remote, merged):
        tip = None
        for ref in ("refs/heads/" + branch, "refs/remotes/origin/" + branch):
            rc, sha, _ = self.git(clone, "rev-parse", "--verify", "-q", ref)
            if rc == 0:
                tip = sha
                break
        if tip and not merged and not self.tag_tip(clone, branch, tip):
            self.failed.append("%s: could not push tag deleted/%s/%s; branch kept" % (clone, branch, self.today))
            return
        if wt:
            rc, _, err = self.git(clone, "worktree", "remove", wt)
            if rc != 0:
                self.failed.append("%s: worktree not removed (%s)" % (wt, err))
                return
            sess = os.path.join(self.projects, session_dir_name(wt))
            if os.path.isdir(sess):
                import shutil
                shutil.rmtree(sess, ignore_errors=True)
        if self.ok(clone, "rev-parse", "--verify", "-q", "refs/heads/" + branch):
            rc, _, err = self.git(clone, "branch", "-D", branch)
            if rc != 0:
                self.failed.append("%s: branch %s not removed (%s)" % (clone, branch, err))
        if remote:
            rc, _, err = self.git(clone, "push", "-q", "origin", "--delete", branch)
            if rc != 0:
                self.failed.append("%s: remote branch %s not removed (%s)" % (clone, branch, err))
        self.say("removed %s%s in %s" % (branch, " and its worktree" if wt else "", clone))

    def clone_pass(self, clone, jobs):
        if not self.ok(clone, "fetch", "-q", "--prune", "origin"):
            self.failed.append("%s: git fetch failed" % clone)
            return
        base = self.default_branch(clone)
        if not base:
            self.failed.append("%s: no default branch on origin" % clone)
            return
        keep = {base, "main", "master"}
        state_of = {}
        for j in jobs:
            b = j.get("branch") or "ops/%s" % j.get("id")
            state_of[b] = j.get("state")
            if j.get("state") in OPEN:
                keep.add(b)
        wts = self.worktrees(clone)
        rc, text, _ = self.git(clone, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin")
        branches = {}
        for ref in text.splitlines():
            if ref.startswith("refs/heads/"):
                branches.setdefault(ref[len("refs/heads/"):], set()).add("local")
            elif ref.startswith("refs/remotes/origin/") and ref != "refs/remotes/origin/HEAD":
                branches.setdefault(ref[len("refs/remotes/origin/"):], set()).add("remote")
        rc, cur, _ = self.git(clone, "rev-parse", "--abbrev-ref", "HEAD")
        keep.add(cur)
        for b, where in sorted(branches.items()):
            if b in keep:
                continue
            ref = ("refs/heads/" if "local" in where else "refs/remotes/origin/") + b
            merged = self.ok(clone, "merge-base", "--is-ancestor", ref, "refs/remotes/origin/" + base)
            done = state_of.get(b) in FINAL
            stale = False
            if not merged and not done and b.startswith("ops/"):
                rc, ts, _ = self.git(clone, "log", "-1", "--format=%ct", ref)
                stale = rc == 0 and ts.isdigit() and self.now - int(ts) >= STALE_DAYS * 86400
            if merged or done or stale:
                self.remove(clone, b, wts.get(b), "remote" in where, merged)
        self.git(clone, "worktree", "prune")

    # ---- logs
    def logs_pass(self, held_logs):
        cut = self.now - LOG_DAYS * 86400
        for p in glob.glob(os.path.join(self.sd, "logs", "*")):
            base = os.path.splitext(p)[0]
            if any(os.path.splitext(h)[0] == base for h in held_logs if h):
                continue
            try:
                if os.path.getmtime(p) < cut:
                    os.remove(p)
            except OSError:
                pass

    def board(self, lane):
        if not self.failed:
            return
        text = "The nightly cleaner could not clean these (%s):\n" % self.today + "\n".join(
            "- " + f for f in self.failed)
        repo = None
        for f in self.failed:
            rel = os.path.relpath(f.split(":", 1)[0], self.root).split(os.sep)
            if len(rel) >= 2 and not rel[0].startswith("."):
                repo = "%s/%s" % (rel[0], rel[1] if rel[1] != ".wt" else rel[2])
                break
        try:
            j = self.hub.create_job({"flow": "v3", "repo": repo or "ops/cleaner", "path": "",
                                     "title": "cleaner: could not clean", "prompt": text,
                                     "idempotency_key": "cleaner-%s-%s" % (lane or "lane", self.today)})
            self.hub.set_flag(str(j["id"]), "devops", "cleaner: %d item(s) left, see the job's prompt" % len(self.failed))
            self.say("posted %d item(s) to the board (job %s)" % (len(self.failed), j["id"]))
        except (HubError, KeyError, TypeError) as e:
            self.say("could not post to the board: %s" % e)
        for f in self.failed:
            self.say("left: " + f)


def run(hub, state_dir, work_root, now, out=None, claude_projects=None, run=subprocess.run):
    out = out or sys.stdout
    li = state.load(state_dir).get("listener") or {}
    slots, aux = li.get("slots") or {}, li.get("aux") or {}
    c = Cleaner(hub, state_dir, work_root, now, out,
                claude_projects or os.path.expanduser("~/.claude/projects"), run=run)
    c.logs_pass([s.get("log") for s in list(slots.values()) + list(aux.values())])
    try:
        jobs = [j for j in hub.jobs() or [] if isinstance(j, dict)]
    except HubError as e:
        c.say("skipped: the hub cannot say whether a job is building (%s)" % e)
        return 0
    building = [j["id"] for j in jobs if j.get("state") == "building"]
    if building:
        c.say("skipped: job(s) building: %s" % ", ".join(map(str, building)))
        return 0
    if slots:
        c.say("skipped: this device holds job(s) %s" % ", ".join(sorted(slots)))
        return 0
    for git_dir in sorted(glob.glob(os.path.join(work_root, "*", "*", ".git"))):
        clone = os.path.dirname(git_dir)
        if os.path.basename(os.path.dirname(clone)).startswith("."):
            continue
        c.clone_pass(clone, jobs)
    c.board(li.get("lane"))
    return 1 if c.failed else 0


def main(env=None, out=None):
    from opsctl import config, workspace
    from opsctl.hub import CliHub
    env = dict(os.environ if env is None else env)
    env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    root = env.get("OPSCTL_WORK_ROOT") or workspace.default_root(env)
    return run(CliHub(cli=config.hub_cli(env), env=env), config.state_dir(env), root, time.time(), out=out)
