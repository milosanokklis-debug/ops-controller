"""Where each agent works. A job's repo is cloned once to <work_root>/<owner>/<repo>; each Builder gets its own
git worktree <work_root>/<owner>/.wt/<repo>/<job id> (a repo name cannot start with a dot, so no repo collides
with it) on the job's branch (job.branch when origin has it, else
ops/<job id> from origin's default branch). BigBossSteven and Devops use that worktree; the Qualifier gets a scratch
dir under the state dir and clones nothing itself.

Git runs with the GitHub account the settings map for the repo (accounts.GitHub): its GH_TOKEN and gh's credential
helper, never another account. The token stays in env, never in argv or a remote URL.
"""
import os
import re
import subprocess

from opsctl import claude

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$")
_BRANCH = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}$")
TIMEOUT = 600


class WorkspaceError(Exception):
    pass


def default_root(env=os.environ):
    return os.path.join(env.get("XDG_DATA_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"),
                                                                 ".local", "share"), "opsctl", "work")


def _url(repo):
    return "https://github.com/%s.git" % repo


def check_branch(b):
    if not isinstance(b, str) or not _BRANCH.match(b) or ".." in b or b.endswith((".", "/", ".lock")) or "//" in b:
        raise WorkspaceError("bad branch name: %r" % (b,))
    return b


class Preparer:
    def __init__(self, work_root, state_dir, env, github=None, url_for=_url, run=subprocess.run):
        self.root, self.state_dir, self.env = work_root, state_dir, dict(env)
        self.github, self.url_for, self.run = github, url_for, run

    def _git(self, env, *args, cwd=None, check=True):
        try:
            p = self.run(["git", *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                         timeout=TIMEOUT)
        except (OSError, subprocess.SubprocessError) as e:
            raise WorkspaceError("git %s: %s" % (args[0], e))
        if check and p.returncode != 0:
            raise WorkspaceError("git %s failed: %s" % (args[0], " ".join((p.stderr or "").split())[:300]))
        return p

    def _names(self, job):
        jid = str(job.get("id") or "")
        if not _ID.match(jid) or ".." in jid:
            raise WorkspaceError("bad job id: %r" % jid)
        try:
            repo = claude.parse_repo(job.get("repo"))
        except claude.RepoError as e:
            raise WorkspaceError(str(e))
        owner, name = repo.split("/", 1)
        for part in (owner, name):
            if not _PART.match(part) or part in (".", "..") or ".." in part:
                raise WorkspaceError("bad repo: %r" % job.get("repo"))
        if job.get("branch"):
            check_branch(job["branch"])
        return jid, owner, name

    def __call__(self, job, role):
        jid, owner, name = self._names(job)
        overlay = {}
        if self.github is not None:
            _, overlay = self.github.env_for("%s/%s" % (owner, name), self.env)  # AccountError: no fallback
            overlay = dict(overlay)
        if role == "qualifier":
            d = os.path.join(self.state_dir, "qualify", jid)
            os.makedirs(d, mode=0o700, exist_ok=True)
            return d, overlay
        env = {k: v for k, v in self.env.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
        env.update(overlay)
        env["GIT_TERMINAL_PROMPT"] = "0"
        clone = os.path.join(self.root, owner, name)
        wt = os.path.join(self.root, owner, ".wt", name, jid)
        branch = job.get("branch") or "ops/%s" % jid
        if role in ("steven", "devops") and os.path.isdir(wt):
            overlay["OPSCTL_BRANCH"] = branch
            return wt, overlay
        if not os.path.isdir(os.path.join(clone, ".git")):
            os.makedirs(os.path.dirname(clone), mode=0o700, exist_ok=True)
            self._git(env, "clone", "-q", "--", self.url_for("%s/%s" % (owner, name)), clone)
        else:
            self._git(env, "fetch", "-q", "--prune", "origin", cwd=clone)
        if not os.path.isdir(wt):
            base = self._default(env, clone)
            if branch == base:
                raise WorkspaceError("job branch %r is origin's default branch; a Builder never works on it" % branch)
            os.makedirs(os.path.dirname(wt), mode=0o700, exist_ok=True)
            self._git(env, "worktree", "prune", cwd=clone)
            has = lambda ref: self._git(env, "rev-parse", "--verify", "-q", ref, cwd=clone, check=False).returncode == 0
            if has("refs/heads/%s" % branch):  # keep local work, even unpushed commits
                self._git(env, "worktree", "add", "-q", wt, branch, cwd=clone)
            elif has("refs/remotes/origin/%s" % branch):
                self._git(env, "worktree", "add", "-q", "-b", branch, wt, "origin/%s" % branch, cwd=clone)
            else:
                self._git(env, "worktree", "add", "-q", "-b", branch, wt, "origin/%s" % base, cwd=clone)
        overlay["OPSCTL_BRANCH"] = branch
        return wt, overlay

    def _default(self, env, clone):
        p = self._git(env, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD", cwd=clone, check=False)
        ref = (p.stdout or "").strip()
        if p.returncode == 0 and ref.startswith("origin/"):
            return ref[len("origin/"):]
        for b in ("main", "master"):
            if self._git(env, "rev-parse", "--verify", "-q", "refs/remotes/origin/" + b, cwd=clone,
                         check=False).returncode == 0:
                return b
        raise WorkspaceError("cannot find origin's default branch in %s" % clone)
