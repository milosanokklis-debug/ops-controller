"""Where each agent works. A job's repo is cloned once to <work_root>/<repo> (default ~/code, settings `work_root`;
an existing clone there is reused only when its origin is the job's repo); each Builder gets its own git worktree
<work_root>/.wt/<repo>/<job id> (a repo name cannot start with a dot, so no repo collides with it) on the job's
branch (job.branch when origin has it, else ops/<job id> from origin's default branch). A worktree that an
earlier version made under the legacy root (<legacy_root>/<owner>/.wt/<repo>/<job id>) is used as it is, so an
in-flight job's Claude session (tied to its cwd) can still be resumed. Clones opsctl uses get the local git
config opsctl.managed=true when opsctl cloned them itself; the cleaner looks only at those, so the owner's own
checkout at <work_root>/<repo> is used for jobs but never cleaned. Every clone a worktree is made from gets a
gitleaks-only pre-push hook (opsctl/hooks) unless it has local hooks of its own. BigBossSteven and Devops use that
worktree; the Qualifier gets a scratch dir under the state dir and clones nothing itself, and BigBossSteven answering
the Qualifier's questions (job needs_answers) gets its steven/ subdir. A local-builder job (no repo change, no PR)
gets the folder
<state>/local/<job id> instead, for its Builder, BigBossSteven and Devops alike: no clone, no worktree, no branch.

A job with `related_repos` (at most 5) gets a worktree in each of them too, on the same branch and in the same
layout; cwd stays the primary repo's worktree and OPSCTL_WORKTREES (JSON, repo -> path) names them all. Every
related repo must map to the primary's GitHub account; a bad name, too many repos or another account refuses the
job before anything is cloned.

Several Builders may work on one repo at once (listener max_builds_per_repo), each in its own worktree. Clone, fetch
and `worktree add` on the shared clone run under a per-repo lock: an flock on <root>/.wt/.locks/<repo> (the
legacy layout locks <legacy>/<owner>/.wt/.locks/<repo>), waited for up to LOCK_WAIT seconds. A fetch that fails
because another git (a Builder's own fetch in its worktree) holds one of git's .lock files is retried a few times.
A hub repo's worktree gets its codebase map (opsctl/codemap.py) after that lock is released.

Git runs with the GitHub account the settings map for the repo (accounts.GitHub): its GH_TOKEN and gh's credential
helper, never another account. The token stays in env, never in argv or a remote URL.
"""
import contextlib
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time

from opsctl import attachments, claude, codemap, instance

_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$")
_BRANCH = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}$")
TIMEOUT = 600
LOCK_WAIT = 60   # seconds to wait for another process's work on the same clone (the listener's tick waits too)
GIT_TRIES = 4    # attempts of a fetch that failed on another git's .lock file; nothing else is retried (a partial
                 # clone or worktree add leaves files behind)
_GIT_LOCKED = re.compile(r"cannot lock ref|Unable to create '[^']*\.lock'|\.lock': File exists")
HOOKS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hooks")


class WorkspaceError(Exception):
    pass


class CloneMismatch(WorkspaceError):
    """The local clone's origin is a different repo than the job's."""


def _home(env):
    return env.get("HOME") or os.path.expanduser("~")


def legacy_root(env=os.environ):
    """The work root of earlier versions (<owner>/<repo> layout); only its existing worktrees are still used. None for
    a named instance (opsctl/instance.py): the legacy root belongs to the default one."""
    if instance.name(env):
        return None
    return os.path.join(env.get("XDG_DATA_HOME") or os.path.join(_home(env), ".local", "share"), "opsctl", "work")


def work_root(env=os.environ, conf=None):
    """OPSCTL_WORK_ROOT, else the settings' work_root, else ~/code."""
    if env.get("OPSCTL_WORK_ROOT"):
        return env["OPSCTL_WORK_ROOT"]
    w = (conf or {}).get("work_root")
    if w:
        return os.path.join(_home(env), w[2:]) if w.startswith("~/") else w
    return os.path.join(_home(env), "code")


def _redact(url):
    """A remote URL without any user:password@ part."""
    return re.sub(r"//[^/@\s]*@", "//", url or "")


def same_repo(url, repo):
    try:
        return claude.parse_repo(url) == claude.parse_repo(repo)
    except claude.RepoError:
        return False


def repo_url(repo):
    return "https://github.com/%s.git" % repo


def check_branch(b):
    if not isinstance(b, str) or not _BRANCH.match(b) or ".." in b or b.endswith((".", "/", ".lock")) or "//" in b:
        raise WorkspaceError("bad branch name: %r" % (b,))
    return b


def job_id(value):
    """value as text, when it can be part of a path and a branch name."""
    jid = str(value or "")
    if not _ID.match(jid) or ".." in jid:
        raise WorkspaceError("bad job id: %r" % jid)
    return jid


class Preparer:
    def __init__(self, work_root, state_dir, env, github=None, url_for=repo_url, run=subprocess.run, legacy_root=None,
                 attach=None, lane=None):
        self.root, self.state_dir, self.env, self.legacy = work_root, state_dir, dict(env), legacy_root
        self.github, self.url_for, self.run, self.attach, self.lane = github, url_for, run, attach, lane
        self.sleep = time.sleep
        self._canon = {}

    @contextlib.contextmanager
    def _repo_lock(self, wt_root, name):
        """Hold <wt_root>/.locks/<name> (a repo name never starts with a dot, so .locks is no repo's folder)."""
        d = os.path.join(wt_root, ".locks")
        os.makedirs(d, mode=0o700, exist_ok=True)
        fd = os.open(os.path.join(d, name), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            deadline = time.monotonic() + LOCK_WAIT
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise WorkspaceError("repo %s: another worktree setup still runs after %d s; try again"
                                             % (name, LOCK_WAIT))
                    self.sleep(0.2)
            yield
        finally:
            os.close(fd)  # closing the descriptor releases the lock

    def _git(self, env, *args, cwd=None, check=True):
        tries = GIT_TRIES if args[0] == "fetch" else 1
        for n in range(tries):
            try:
                p = self.run(["git", *args], cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                             text=True, timeout=TIMEOUT)
            except (OSError, subprocess.SubprocessError) as e:
                raise WorkspaceError("git %s: %s" % (args[0], e))
            if p.returncode == 0 or n == tries - 1 or not _GIT_LOCKED.search(p.stderr or ""):
                break
            self.sleep(1 + n)  # another git (a Builder's own, in its worktree) holds a .lock file: wait, try again
        if check and p.returncode != 0:
            raise WorkspaceError("git %s failed: %s" % (args[0], " ".join((p.stderr or "").split())[:300]))
        return p

    @staticmethod
    def _jid(job):
        return job_id(job.get("id"))

    def _names(self, job):
        jid = self._jid(job)
        raw = job.get("repo")
        owner = getattr(self.github, "default_login", None)
        try:
            repo = claude.parse_repo(raw, owner=owner)
        except claude.RepoError as e:
            if owner is None and isinstance(raw, str) and "/" not in raw and claude.bare_name(raw):
                raise WorkspaceError("repo %r has no owner and no GitHub login is set as github.default in the "
                                     "settings (opsctl setup --github ...); use owner/name or set it" % raw)
            raise WorkspaceError(str(e))
        owner, name = repo.split("/", 1)
        for part in (owner, name):
            if not _PART.match(part) or part in (".", "..") or ".." in part:
                raise WorkspaceError("bad repo: %r" % job.get("repo"))
        if job.get("branch"):
            check_branch(job["branch"])
        return jid, owner, name

    def _related(self, job, primary):
        """The job's related repos as owner/name, the primary and duplicates dropped."""
        try:
            repos = claude.job_repos(job, owner=getattr(self.github, "default_login", None))
        except claude.RepoError as e:
            raise WorkspaceError("related_repos: %s" % e)
        for r in repos:
            for part in r.split("/", 1):
                if not _PART.match(part) or ".." in part:
                    raise WorkspaceError("bad related repo: %r" % r)
        return [r for r in repos if r != primary]

    def _exists(self, repo):
        return self.github.repo_exists(repo, self.github.child_env(repo, self.env))

    def _work_repo(self, job, owner, name, may_miss=False):
        """Work lane: (owner, name) of the primary repo, checked on GitHub before anything is fetched or cloned. An
        owner that is not github.default and has no github.accounts entry is the personal one: the job falls back to
        <github.default>/<name> when that exists. Anything not found raises a WorkspaceError that says so, except a
        repo under github.default with may_miss: the Qualifier can have it created (opsctl/newrepo.py)."""
        primary, d = "%s/%s" % (owner, name), self.github.default_login
        known = self.github.known_owner(primary)
        if known and self._exists(primary):
            return owner, name
        _, d_owner, d_name = self._names(dict(job, repo=name))  # the bare name: github.default's repo
        alt = "%s/%s" % (d_owner, d_name)
        if alt != primary.lower() and self._exists(alt):
            return d_owner, d_name
        if may_miss and alt == primary.lower():
            return owner, name
        if known:
            raise WorkspaceError("repo %s was not found on GitHub%s; fix the job's repo" % (
                primary, "" if alt == primary.lower() else " and %s was not found either" % alt))
        raise WorkspaceError("repo %s is not a work repo here (owner %s is not github.default %s and has no "
                             "github.accounts entry) and %s was not found; fix the job's repo"
                             % (primary, owner, d, alt))

    def __call__(self, job, role):
        scratch = role == "qualifier" or (role == "steven" and job.get("state") == "needs_answers")
        if not job.get("repo"):  # hub v3.51: the Qualifier picks it, with the lane's default account
            local = job.get("agent") == "local-builder" and job.get("project_id")  # a workspace job (hub v3.76)
            if not (scratch or local or role in ("taskmaster", "pm")):
                raise WorkspaceError("the job has no main repo")
            jid, primary, related = self._jid(job), "", []
        else:
            jid, owner, name = self._names(job)
            primary = "%s/%s" % (owner, name)
            related = self._related(job, primary)
            if self.lane == "work" and self.github is not None and self.github.default_login:
                owner, name = self._work_repo(job, owner, name, may_miss=scratch or role == "pm")
                primary = "%s/%s" % (owner, name)
                related = [r for r in related if r != primary]
        overlay = {}
        if self.github is not None:
            login, overlay = self.github.env_for(primary, self.env)  # AccountError: no fallback
            overlay = dict(overlay)
            for r in related:  # one GH_TOKEN serves the whole job
                other = self.github.login_for(r)
                if other != login:
                    raise WorkspaceError("related repo %s uses GitHub account %s and %s uses %s: a job works with "
                                         "one account" % (r, other, primary, login))
        if primary:
            overlay["OPSCTL_REPO"] = primary  # the repo the job resolved to (a bare name gets the lane's login)
        # the job's attachments live in the state dir, never in a worktree; the folder exists even when empty
        folder = attachments.make_folder(self.state_dir, jid)
        if self.attach:
            self.attach(job, folder)
        overlay["OPSCTL_ATTACHMENTS"] = folder
        if scratch:
            # Steven answering the Qualifier's questions: a steven/ subdir of the scratch dir (no worktree, no
            # branch: the job is not approved yet); it reads repos with gh or shallow clones there
            d = os.path.join(self.state_dir, "qualify", jid, *(["steven"] if role == "steven" else []))
            os.makedirs(d, mode=0o700, exist_ok=True)
            return d, overlay
        if role in ("scribe", "manager", "pm"):  # they change no repo: a scratch dir, no worktree
            d = os.path.join(self.state_dir, role, jid)
            os.makedirs(d, mode=0o700, exist_ok=True)
            return d, overlay
        if job.get("agent") == "local-builder" and role in ("builder", "steven", "devops"):
            # a local job changes no repo: its own folder, the same on every relaunch (resume needs the same cwd);
            # kept after the job, the full report stays there
            d = os.path.join(self.state_dir, "local", jid)
            os.makedirs(d, mode=0o700, exist_ok=True)
            os.chmod(d, 0o700)
            return d, overlay
        env = {k: v for k, v in self.env.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}
        env.update(overlay)
        env["GIT_TERMINAL_PROMPT"] = "0"
        if role == "auditor":  # a fresh read-only snapshot per audit cycle: no branch, no worktree, nothing pushed
            d = os.path.join(self.state_dir, "audit", jid)
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d, mode=0o700)
            paths = {}
            history = ["--filter=blob:none"] if job.get("auditor") == "agent-improver" else ["--depth", "1"]
            for r in [primary] + related:
                paths[r] = os.path.join(d, r.split("/", 1)[1])
                self._git(env, "clone", "-q", *history, "--", self.url_for(r), paths[r])
            overlay["OPSCTL_WORKTREES"] = json.dumps(paths, sort_keys=True)
            return d, overlay
        if role == "taskmaster":  # the versions that run (checks.facts), remade for every run
            d = os.path.join(self.state_dir, "taskmaster", jid)
            shutil.rmtree(d, ignore_errors=True)
            os.makedirs(d, mode=0o700)
            paths = {}
            for r, sha in job["versions"].items():
                paths[r] = os.path.join(d, r.split("/", 1)[1])
                self._git(env, "clone", "-q", "--filter=blob:none", "--no-checkout", "--", self.url_for(r), paths[r])
                self._git(env, "checkout", "-q", "--detach", sha, cwd=paths[r])
            overlay["OPSCTL_WORKTREES"] = json.dumps(paths, sort_keys=True)
            return d, overlay
        branch = job.get("branch") or "ops/%s" % jid
        wt = self._worktree(env, owner, name, jid, branch, role)
        if related:
            paths = {primary: wt}
            for r in related:
                o, n = r.split("/", 1)
                paths[r] = self._worktree(env, o, n, jid, branch, role)
            overlay["OPSCTL_WORKTREES"] = json.dumps(paths, sort_keys=True)
        overlay["OPSCTL_BRANCH"] = branch
        return wt, overlay

    def _canonical(self, repo, env):
        """GitHub's lower-cased full_name for repo (it follows a rename), or None when gh cannot say."""
        key = repo.lower()
        if key not in self._canon:
            try:
                r = self.run(["gh", "api", "repos/%s" % repo, "--jq", ".full_name"], env=env, capture_output=True,
                             text=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                return None
            if r.returncode != 0 or not r.stdout.strip():
                return None  # not cached: a blip must not refuse the repo until a restart
            self._canon[key] = r.stdout.strip().lower()
        return self._canon[key]

    def _renamed(self, got, repo, env):
        """got (an origin URL) and repo name the same GitHub repo under different names."""
        try:
            a = self._canonical(claude.parse_repo(got), env)
        except claude.RepoError:
            return False
        return a is not None and a == self._canonical(repo, env)

    def _worktree(self, env, owner, name, jid, branch, role):
        """The job's worktree in owner/name, cloned and added when missing; Steven, Devops and QA Kevin use an
        existing one."""
        clone = os.path.join(self.root, name)
        wt = os.path.join(self.root, ".wt", name, jid)
        if self.legacy and os.path.isdir(os.path.join(self.legacy, owner, ".wt", name, jid)):
            clone = os.path.join(self.legacy, owner, name)
            wt = os.path.join(self.legacy, owner, ".wt", name, jid)
        lock = self._repo_lock(os.path.dirname(os.path.dirname(wt)), name)  # clone, fetch, worktree add
        if role in ("steven", "devops", "qa-kevin") and os.path.isdir(wt):
            if os.path.isdir(os.path.join(clone, ".git")):
                with lock:
                    self._scan_pushes(env, clone)
            return wt
        with lock:
            url = self.url_for("%s/%s" % (owner, name))
            if os.path.isdir(os.path.join(clone, ".git")):
                got = self._git(env, "remote", "get-url", "origin", cwd=clone, check=False).stdout.strip()
                if got != url and not same_repo(got, "%s/%s" % (owner, name)) \
                        and not self._renamed(got, "%s/%s" % (owner, name), env):
                    raise CloneMismatch("%s is a clone of %s, not %s/%s (same repo name): jobs for %s/%s can't run "
                                         "here until it moves, or set work_root in the settings to another folder"
                                         % (clone, _redact(got) or "nothing", owner, name, owner, name))
                self._git(env, "fetch", "-q", "--prune", "origin", cwd=clone)
            elif os.path.lexists(clone) and (not os.path.isdir(clone) or os.listdir(clone)):
                raise WorkspaceError("%s exists and is not a git clone of %s/%s" % (clone, owner, name))
            else:
                os.makedirs(os.path.dirname(clone), mode=0o700, exist_ok=True)
                self._git(env, "clone", "-q", "--", url, clone)
            self._git(env, "config", "opsctl.managed", "true", cwd=clone)
            self._scan_pushes(env, clone)
            if not os.path.isdir(wt):
                base = self._default(env, clone)
                if branch == base:
                    raise WorkspaceError("job branch %r is origin's default branch; a Builder never works on it"
                                         % branch)
                os.makedirs(os.path.dirname(wt), mode=0o700, exist_ok=True)
                self._git(env, "worktree", "prune", cwd=clone)
                has = lambda ref: self._git(env, "rev-parse", "--verify", "-q", ref, cwd=clone,
                                            check=False).returncode == 0
                if has("refs/heads/%s" % branch):  # keep local work, even unpushed commits
                    self._git(env, "worktree", "add", "-q", wt, branch, cwd=clone)
                elif has("refs/remotes/origin/%s" % branch):
                    self._git(env, "worktree", "add", "-q", "-b", branch, wt, "origin/%s" % branch, cwd=clone)
                else:
                    self._git(env, "worktree", "add", "-q", "-b", branch, wt, "origin/%s" % base, cwd=clone)
        why = codemap.refresh(wt, "%s/%s" % (owner, name), env)
        if why:
            print(why, file=sys.stderr)
        return wt

    def _scan_pushes(self, env, clone):
        """Turn on opsctl's secrets-only pre-push hook, unless the clone has local hooks of its own choosing. Written
        on every call: it reaches existing clones and follows a moved install."""
        got = self._git(env, "config", "--local", "--get", "core.hooksPath", cwd=clone, check=False).stdout.strip()
        if not got or got.rstrip("/").endswith("/opsctl/hooks"):
            self._git(env, "config", "core.hooksPath", HOOKS, cwd=clone)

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
