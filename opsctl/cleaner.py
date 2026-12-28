"""`opsctl clean`: one pass, no model (a systemd timer runs it daily at 04:00).

In the clones opsctl uses (<work_root>/<repo> marked opsctl.managed, an unmarked one that holds a worktree under
<work_root>/.wt/<repo> is marked then, and <legacy_root>/<owner>/<repo> from earlier versions; other checkouts of
the owner are never looked at; a clone's checked-out branch and working files never change) it looks only at ops/
branches and job branches. Each side (local, origin) is judged by its own tip: it goes when that tip is merged into
origin's default branch, when its job is done or dead, or (ops/ only) when it has had no commit for 14 days. A tip
that is not an ancestor of the default is first tagged deleted/<branch>/<YYYY-MM-DD> on origin and goes only once
origin has that tag. A tip with a commit an approved deletion removed (opsctl/ref_delete.py) is never tagged: it
stays. A local branch's job worktree (.wt/<repo>/<job id>) and its Claude session folder go with it;
git refuses a dirty worktree, so no uncommitted work is lost, with one exception: the worktree of a done or dead
job whose only changes are untracked files and whose tip has landed is packed into <state dir>/wt-archive/<job
id>.tgz (never overwritten: -1, -2 ... added) and then removed. A tip has landed when it is an ancestor of the
default, or (done or dead job only, asked of gh) its tip is pushed or its origin branch is gone, and the branch has
a PR, all closed or merged. It counts as merged (no deleted/ tag) when a MERGED PR's head is the tip, as a squash
merge leaves no ancestry; else the tip is tagged first. The default branch, other branches, branches of jobs in
any non-final state and worktrees outside .wt are never touched. Git runs with the repo's mapped GitHub account.

Nothing changes while the hub cannot say which jobs are building. A job that is building, or held by a listener
slot or aux agent of this device, keeps its ops/<id> branch, its job branch and its .wt/<repo>/<id> worktree;
everything else is cleaned in the same run. The check is repeated before every clone, and a clone whose repo lock
(<.wt>/.locks/<repo>, held while a worktree is set up) stays busy is skipped. Agent logs older than 7 days go, except
those of held slots and running Steven, Devops or QA agents. Claude session folders of <work_root>/.wt/<repo>/<id>
worktrees that no longer exist go once untouched for 7 days (no other session folder is looked at). A
<work_root>/.wt/<repo> with no clone at <work_root>/<repo> is reported as orphan and left. What it cannot remove
goes to the board: one v3 draft job "cleaner: could not clean" per day with the devops flag set.
Each opsctl instance (opsctl/instance.py) cleans only its own folders: nothing is removed that resolves (realpath)
outside its work root, its legacy root (the default instance only), its state dir or ~/.claude/projects.
"""
import fcntl
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time

from opsctl import claude, ref_delete, settings, state
from opsctl.hub import HubError

STALE_DAYS = 14
LOG_DAYS = 7
CONSOLE_FILES_DAYS = 7
FINAL = {"done", "dead"}


def session_dir_name(path):
    """The folder Claude Code keeps a cwd's sessions in under ~/.claude/projects."""
    return re.sub(r"[^A-Za-z0-9-]", "-", os.path.abspath(path))


def repo_lock(path):
    """The flock workspace.Preparer holds while it clones, fetches or adds a worktree (<.wt>/.locks/<repo>): the fd,
    or None when it stays busy for a second. OSError when the lock file cannot be opened."""
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    for _ in range(5):
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            time.sleep(0.2)
    os.close(fd)
    return None


class Cleaner:
    def __init__(self, hub, state_dir, work_root, now, out, claude_projects, run=subprocess.run, env=None,
                 legacy_root=None):
        self.hub, self.sd, self.root, self.now, self.out = hub, state_dir, work_root, now, out
        # the folders this instance may remove things in; anything resolving elsewhere is skipped (opsctl/instance.py)
        self.roots = [os.path.realpath(p) for p in (work_root, legacy_root, state_dir, claude_projects) if p]
        self.repo = None  # the repo of the first item left, for the board job
        self.projects, self.run = claude_projects, run
        self.base_env = dict(os.environ if env is None else env, GIT_TERMINAL_PROMPT="0")
        self.env = self.base_env
        self.failed = []
        self.prs = {}
        self.today = time.strftime("%Y-%m-%d", time.gmtime(now))

    def say(self, s):
        self.out.write("clean: %s\n" % s)

    def own(self, path):
        """True when path resolves inside this instance's own folders; else it is skipped, with a line."""
        rp = os.path.realpath(path)
        if any(rp.startswith(r + os.sep) for r in self.roots):
            return True
        self.say("skipped %s: it resolves to %s, outside this instance's folders" % (path, rp))
        return False

    def git(self, cwd, *args):
        try:
            p = self.run(["git", *args], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                         timeout=300, env=self.env)
        except (OSError, subprocess.SubprocessError) as e:
            return 1, "", str(e)
        return p.returncode, (p.stdout or "").strip(), " ".join((p.stderr or "").split())[:300]

    def ok(self, cwd, *args):
        return self.git(cwd, *args)[0] == 0

    # ---- one clone
    def default_branch(self, clone):
        rc, ref, _ = self.git(clone, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
        cands = [ref[len("origin/"):]] if rc == 0 and ref.startswith("origin/") else []
        for b in cands + ["main", "master"]:
            if self.ok(clone, "rev-parse", "--verify", "-q", "refs/remotes/origin/" + b):
                return b
        return None

    def worktrees(self, clone, wt_root):
        """{branch: path or None}: the path when the worktree lies under wt_root, None when it lies elsewhere."""
        rc, text, _ = self.git(clone, "worktree", "list", "--porcelain")
        out, path = {}, None
        top = os.path.realpath(wt_root) + os.sep
        for line in text.splitlines():
            if line.startswith("worktree "):
                path = line[len("worktree "):]
            elif line.startswith("branch refs/heads/") and path:
                out[line[len("branch refs/heads/"):]] = path if os.path.realpath(path).startswith(top) else None
        return out

    def tag_tip(self, clone, branch, tip):
        """True once origin has a deleted/<branch>/<date> tag at tip (an earlier day's tag counts); else the branch is
        kept, and this says why."""
        rc, text, _ = self.git(clone, "ls-remote", "origin", "refs/tags/deleted/%s/*" % branch)
        if rc == 0 and any(line.split()[:1] == [tip] for line in text.splitlines()):
            return True
        tag = "deleted/%s/%s" % (branch, self.today)
        if self.holds_removed(clone, tip):  # only logged: a board job would have an agent push the tag by hand
            self.say("%s: branch %s kept without a tag: it holds a commit that an approved deletion removed" % (clone, branch))
            return False
        if not self.push_tag(clone, tag, tip):
            self.failed.append("%s: could not push tag %s; branch %s kept" % (clone, tag, branch))
            return False
        return True

    def holds_removed(self, clone, tip):
        """Whether tip has, besides what the default branch has, a commit the owner had deleted; also when unsure."""
        try:
            gone = ref_delete.removed(self.sd, self.base_env)
        except OSError:
            return True
        if not gone:
            return False
        rc, text, _ = self.git(clone, "rev-list", tip, "--not", "refs/remotes/origin/%s" % self.default_branch(clone))
        return rc != 0 or not gone.isdisjoint(text.split())

    def push_tag(self, clone, tag, tip):
        if not self.ok(clone, "rev-parse", "--verify", "-q", "refs/tags/" + tag):
            if not self.ok(clone, "tag", tag, tip):
                return False
        if not self.ok(clone, "push", "-q", "origin", "refs/tags/%s" % tag):
            return False
        rc, remote, _ = self.git(clone, "ls-remote", "origin", "refs/tags/%s" % tag)
        return rc == 0 and remote.split()[:1] == [tip]

    def landed(self, clone, b, sha, base, done):
        """(landed?, merged?) for tip sha of branch b; the rule is in the module docstring."""
        if self.ok(clone, "merge-base", "--is-ancestor", sha, "refs/remotes/origin/" + base):
            return True, True
        if not done:
            return False, False
        remote = "refs/remotes/origin/" + b
        if self.ok(clone, "rev-parse", "--verify", "-q", remote) and not self.ok(
                clone, "merge-base", "--is-ancestor", sha, remote):
            return False, False
        if (clone, b) not in self.prs:
            self.prs[clone, b] = self.pr_states(clone, b)
        prs = self.prs[clone, b]
        if not prs or {s for s, _ in prs} - {"CLOSED", "MERGED"}:
            return False, False
        return True, ("MERGED", sha) in prs

    def judge(self, clone, base, sha, done, ops, b):
        """(remove?, merged?) for one side's tip."""
        merged = self.landed(clone, b, sha, base, done)[1]
        if merged or done:
            return True, merged
        if not ops:
            return False, False
        rc, ts, _ = self.git(clone, "log", "-1", "--format=%ct", sha)
        return rc == 0 and ts.isdigit() and self.now - int(ts) >= STALE_DAYS * 86400, False

    def pr_states(self, clone, b):
        """[(state, head sha)] of the PRs headed at branch b (gh, run in the clone), or None when unreadable."""
        try:
            p = self.run(["gh", "pr", "list", "--head", b, "--state", "all", "--json", "state,headRefOid"], cwd=clone,
                         stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60, env=self.env)
            if p.returncode != 0:
                return None
            return [(x["state"], x["headRefOid"]) for x in json.loads(p.stdout)]
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            return None

    def archive_untracked(self, clone, b, sha, base, wt):
        """Pack the untracked files of a done job's worktree. True when it holds nothing but untracked files, its
        tip has landed (see landed) and the archive is written and non-empty."""
        rc, status, _ = self.git(wt, "status", "--porcelain")
        if rc != 0 or not status or any(not line.startswith("?? ") for line in status.splitlines()):
            return False
        if not self.landed(clone, b, sha, base, True)[0]:
            return False
        rc, files, _ = self.git(wt, "ls-files", "--others", "--exclude-standard", "-z")
        names = [n for n in files.split("\0") if n] if rc == 0 else []
        if not names:
            return False
        folder = os.path.join(self.sd, "wt-archive")
        job, path = os.path.basename(wt), None
        try:
            os.makedirs(folder, exist_ok=True)
            for n in range(1000):
                path = os.path.join(folder, "%s%s.tgz" % (job, "-%d" % n if n else ""))
                try:
                    f = open(path, "xb")
                    break
                except FileExistsError:
                    continue
            else:
                raise OSError("no free archive name for %s" % job)
            with f, tarfile.open(fileobj=f, mode="w:gz") as t:
                for name in names:
                    t.add(os.path.join(wt, name), arcname=name)
            with tarfile.open(path) as t:
                if len(t.getnames()) < len(names):
                    raise OSError("%s lacks files" % path)
        except (OSError, tarfile.TarError) as e:
            if path and os.path.exists(path):
                os.unlink(path)
            self.failed.append("%s: untracked files not archived (%s)" % (wt, e))
            return None
        self.say("archived untracked files of %s to %s" % (wt, path))
        return True

    def remove_local(self, clone, b, sha, merged, wt, base, done):
        if not merged and not self.tag_tip(clone, b, sha):
            return
        if wt:
            if not self.own(wt):
                return
            rc, _, err = self.git(clone, "worktree", "remove", wt)  # git refuses a dirty worktree
            if rc != 0:
                packed = done and self.archive_untracked(clone, b, sha, base, wt)
                if packed:
                    rc, _, err = self.git(clone, "worktree", "remove", "--force", wt)
                if rc != 0:
                    if packed is not None:
                        self.failed.append("%s: worktree not removed (%s)" % (wt, err))
                    return
            sess = os.path.join(self.projects, session_dir_name(wt))
            if os.path.isdir(sess) and self.own(sess):
                shutil.rmtree(sess, ignore_errors=True)
        rc, _, err = self.git(clone, "branch", "-D", b)
        if rc != 0:
            self.failed.append("%s: branch %s not removed (%s)" % (clone, b, err))
            return
        self.say("removed local %s%s in %s" % (b, " and its worktree" if wt else "", clone))

    def remove_remote(self, clone, b, sha, merged):
        if not merged and not self.tag_tip(clone, b, sha):
            return
        rc, tip_now, _ = self.git(clone, "ls-remote", "origin", "refs/heads/" + b)
        if rc != 0 or tip_now.split()[:1] != [sha]:
            return  # it moved since the fetch: judged again tomorrow
        rc, _, err = self.git(clone, "push", "-q", "origin", ":refs/heads/" + b)
        if rc != 0:
            self.failed.append("%s: origin/%s not removed (%s)" % (clone, b, err))
            return
        self.say("removed origin/%s of %s" % (b, clone))

    def lock(self, path):
        try:
            return repo_lock(path)
        except OSError as e:
            self.failed.append("%s: lock: %s" % (path, e))
            return None

    def clone_pass(self, clone, jobs, wt_root, protected=frozenset()):
        from opsctl.workspace import WorkspaceError, check_branch
        if not self.ok(clone, "fetch", "-q", "--prune", "origin"):
            self.failed.append("%s: git fetch failed" % clone)
            return
        base = self.default_branch(clone)
        if not base:
            self.failed.append("%s: no default branch on origin" % clone)
            return
        state_of = {(j.get("branch") or "ops/%s" % j.get("id")): j.get("state") for j in jobs}
        keep = {base, "main", "master"} | {(j.get("branch") or "ops/%s" % j.get("id")) for j in jobs
                                           if j.get("state") not in FINAL}  # any live job on a branch keeps it
        keep.add(self.git(clone, "rev-parse", "--abbrev-ref", "HEAD")[1])
        keep |= {"ops/%s" % p for p in protected} | {j.get("branch") for j in jobs if str(j.get("id")) in protected}
        wts = self.worktrees(clone, wt_root)
        keep |= {b for b, p in wts.items() if p and os.path.basename(p) in protected}
        sides = {}
        text = self.git(clone, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads",
                        "refs/remotes/origin")[1]
        for line in text.splitlines():
            ref, _, sha = line.partition(" ")
            for prefix, side in (("refs/heads/", "local"), ("refs/remotes/origin/", "remote")):
                if ref.startswith(prefix) and ref != "refs/remotes/origin/HEAD":
                    sides.setdefault(ref[len(prefix):], {})[side] = sha
        for b, tips in sorted(sides.items()):
            ops = b.startswith("ops/")
            if b in keep or not (ops or b in state_of):
                continue
            try:
                check_branch(b)
            except WorkspaceError:
                continue
            done = state_of.get(b) in FINAL
            if "local" in tips and not (b in wts and wts[b] is None):  # skip a worktree outside the root
                go, merged = self.judge(clone, base, tips["local"], done, ops, b)
                if go:
                    self.remove_local(clone, b, tips["local"], merged, wts.get(b), base, done)
            if "remote" in tips:
                go, merged = self.judge(clone, base, tips["remote"], done, ops, b)
                if go:
                    self.remove_remote(clone, b, tips["remote"], merged)
        self.git(clone, "worktree", "prune")

    def sessions_pass(self, wt_root, protected):
        """Claude session folders of job worktrees under wt_root that are gone, untouched for LOG_DAYS, go. The
        folder name is lossy (session_dir_name), so any doubt keeps it."""
        pres = [session_dir_name(d) + "-" for d in glob.glob(os.path.join(wt_root, "*")) if os.path.isdir(d)]
        parent = os.path.dirname(os.path.abspath(wt_root))
        others = [d for d in glob.glob(os.path.join(parent, "*")) + glob.glob(os.path.join(parent, ".*"))
                  if os.path.isdir(d) and os.path.abspath(d) != os.path.abspath(wt_root)]
        live = [session_dir_name(d) for d in glob.glob(os.path.join(wt_root, "*", "*")) + others if os.path.isdir(d)]
        held = ["-%s-" % re.sub(r"[^A-Za-z0-9-]", "-", p) for p in protected]
        cut, n = self.now - LOG_DAYS * 86400, 0
        for name in sorted(os.listdir(self.projects)) if os.path.isdir(self.projects) else []:
            d = os.path.join(self.projects, name)
            if not any(name.startswith(p) for p in pres) or any(
                    name == x or name.startswith(x + "-") for x in live) or any(h in name + "-" for h in held):
                continue
            if not self.own(d):
                continue
            try:
                if max([os.path.getmtime(d)] + [e.stat(follow_symlinks=False).st_mtime for e in os.scandir(d)]) < cut:
                    shutil.rmtree(d)
                    n += 1
            except OSError as e:
                self.failed.append("%s: session folder not removed (%s)" % (d, e))
        if n:
            self.say("removed %d session folder(s) of gone worktrees" % n)

    # ---- logs
    def logs_pass(self, held_logs):
        cut = self.now - LOG_DAYS * 86400
        held = {os.path.splitext(h)[0] for h in held_logs if h}
        for p in glob.glob(os.path.join(self.sd, "logs", "*")):
            if os.path.splitext(p)[0] in held:
                continue
            try:
                if os.path.getmtime(p) < cut and self.own(p):
                    os.remove(p)
            except OSError:
                pass

    def attachments_pass(self, jobs):
        """A final job's downloaded attachments go; a live job's stay for the agent that resumes."""
        for j in jobs:
            jid = str(j.get("id"))
            d = os.path.join(self.sd, "attachments", jid)
            if (j.get("state") in FINAL and re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", jid) and ".." not in jid
                    and os.path.lexists(d) and self.own(d)):
                shutil.rmtree(d, ignore_errors=True)

    def console_attachments_pass(self):
        """The console's saved owner files (<state>/console-attachments/<lane>/<seq>) go after CONSOLE_FILES_DAYS."""
        cut = self.now - CONSOLE_FILES_DAYS * 86400
        for d in glob.glob(os.path.join(self.sd, "console-attachments", "*", "*")):
            try:
                if os.path.isdir(d) and not os.path.islink(d) and os.path.getmtime(d) < cut and self.own(d):
                    shutil.rmtree(d)
            except OSError as e:
                self.failed.append("%s: console attachments not removed (%s)" % (d, e))

    def board(self, lane):
        if not self.failed:
            return
        text = "The nightly cleaner could not clean these (%s):\n" % self.today + "\n".join(
            "- " + f for f in self.failed)
        repo = self.repo
        if lane not in settings.LANES:
            self.say("no lane (listener state and settings have none): board job not posted")
            for f in self.failed:
                self.say("left: " + f)
            return
        try:
            j = self.hub.create_job({"flow": "v3", "lane": lane, "repo": repo or "ops/cleaner", "path": ".",
                                     "title": "cleaner: could not clean", "prompt": text,
                                     "idempotency_key": "cleaner-%s-%s" % (lane, self.today)})
            self.hub.set_flag(str(j["id"]), "devops", "cleaner: %d item(s) left, see the job's prompt" % len(self.failed))
            self.say("posted %d item(s) to the board (job %s)" % (len(self.failed), j["id"]))
        except (HubError, KeyError, TypeError) as e:
            self.say("could not post to the board: %s" % e)
        for f in self.failed:
            self.say("left: " + f)


def _repos_of(job):
    """The owner/repo names of a job, related repos included; an unparseable live job counts for every clone (it
    keeps branches, never frees one)."""
    try:
        return set(claude.job_repos(job))
    except claude.RepoError:
        return {"*"} if job.get("state") not in FINAL else set()


def _clones(work_root, legacy_root, env, run, say):
    """(clone, owner/repo, worktrees dir) for each clone opsctl uses: <work_root>/<repo> marked opsctl.managed (an
    unmarked one holding a worktree under <work_root>/.wt/<repo> is marked now), and every
    <legacy_root>/<owner>/<repo> (the layout of earlier versions, all opsctl's own)."""
    found = []
    for git_dir in sorted(glob.glob(os.path.join(work_root or "", "*", ".git"))) if work_root else []:
        clone = os.path.dirname(git_dir)
        name = os.path.basename(clone)
        if name.startswith("."):
            continue
        g = lambda *a: run(["git", "-C", clone, *a], env=env, stdin=subprocess.DEVNULL, capture_output=True,
                           text=True, timeout=60)
        wts = os.path.join(work_root, ".wt", name)
        try:
            if os.path.islink(clone):
                continue
            if g("config", "--get", "opsctl.managed").stdout.strip() != "true":
                top = os.path.realpath(wts) + os.sep
                if not any(line.startswith("worktree ") and os.path.realpath(line[9:]).startswith(top)
                           for line in g("worktree", "list", "--porcelain").stdout.splitlines()):
                    continue  # the owner's own checkout, no job worktree in it: never touched
                p = g("config", "opsctl.managed", "true")
                if p.returncode != 0:
                    say("could not mark %s as managed, skipped (%s)" % (clone, (p.stderr or "").strip()))
                    continue
                say("marked %s as managed" % clone)
            repo = claude.parse_repo(g("remote", "get-url", "origin").stdout.strip())
        except (OSError, subprocess.SubprocessError):
            continue
        except claude.RepoError:
            repo = None  # not a GitHub origin: every job's branches are kept, no account is used
        found.append((clone, repo, wts))
    for d in sorted(glob.glob(os.path.join(work_root, ".wt", "*"))) if work_root else []:
        name = os.path.basename(d)
        if os.path.isdir(d) and not os.path.isdir(os.path.join(work_root, name, ".git")):
            say("orphan %s: no clone at %s, left as is" % (d, os.path.join(work_root, name)))
    for git_dir in sorted(glob.glob(os.path.join(legacy_root, "*", "*", ".git"))) if legacy_root else []:
        clone = os.path.dirname(git_dir)
        owner, repo = os.path.basename(os.path.dirname(clone)), os.path.basename(clone)
        if owner.startswith(".") or repo.startswith(".") or os.path.islink(clone) or os.path.islink(
                os.path.dirname(clone)):
            continue
        found.append((clone, ("%s/%s" % (owner, repo)).lower(), os.path.join(legacy_root, owner, ".wt", repo)))
    return found


def run(hub, state_dir, work_root, now, out=None, claude_projects=None, run=subprocess.run, github=None, env=None,
        legacy_root=None, lane=None):
    out = out or sys.stdout
    c = Cleaner(hub, state_dir, work_root, now, out, claude_projects or os.path.expanduser("~/.claude/projects"),
                run=run, env=env, legacy_root=legacy_root)

    def look():
        """(why the run stops, jobs, listener state, protected job ids)."""
        li = state.load(state_dir).get("listener") or {}
        try:
            jobs = [j for j in hub.jobs() or [] if isinstance(j, dict)]
        except HubError as e:
            return "the hub cannot say whether a job is building (%s)" % e, None, li, None
        protected = set(li.get("slots") or {}) | {k.split(":")[0] for k in li.get("aux") or {}}
        protected |= {str(j["id"]) for j in jobs if j.get("state") == "building"}
        return None, jobs, li, protected

    why, jobs, li, protected = look()
    if why:
        c.say("skipped: " + why)
        return 0
    if protected:
        c.say("protected job(s) %s" % ", ".join(sorted(protected)))
    c.logs_pass([a.get("log") for a in list((li.get("slots") or {}).values()) + list((li.get("aux") or {}).values())])
    c.attachments_pass(jobs)
    c.console_attachments_pass()
    for clone, here, wts in _clones(work_root, legacy_root, c.base_env, run, c.say):
        why, jobs, li, protected = look()  # a job may have started since the last clone
        if why:
            c.say("stopped: " + why)
            break
        c.env = c.base_env
        n = len(c.failed)
        if github is not None and here:
            try:
                _, overlay = github.env_for(here, c.base_env)
                c.env = dict({k: v for k, v in c.base_env.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")},
                             **overlay)
            except Exception as e:
                c.failed.append("%s: GitHub account: %s" % (clone, e))
                c.repo = c.repo or here
                continue
        mine = jobs if here is None else [j for j in jobs if _repos_of(j) & {here, "*"}]
        fd = c.lock(os.path.join(os.path.dirname(wts), ".locks", os.path.basename(clone)))
        if fd is None:
            c.say("%s busy, skipped" % clone)
            continue
        try:
            c.clone_pass(clone, mine, wts, protected)  # another repo's branches mean nothing here
        finally:
            os.close(fd)
        if len(c.failed) > n:
            c.repo = c.repo or here
    if not why and work_root:
        c.sessions_pass(os.path.join(work_root, ".wt"), protected)
    c.board(li.get("lane") or lane)
    return 1 if c.failed else 0


def main(env=None, out=None):
    from opsctl import config, settings, workspace
    from opsctl.accounts import GitHub
    from opsctl.hub import CliHub
    env = dict(os.environ if env is None else env)
    env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
    try:
        conf = settings.load(env)
    except settings.SettingsError as e:
        (out or sys.stdout).write("clean: %s\n" % e)
        return 1
    return run(CliHub(cli=config.hub_cli(env), env=env), config.state_dir(env), workspace.work_root(env, conf),
               time.time(), out=out, github=GitHub(conf["github"], env), env=env,
               claude_projects=os.path.join(env.get("HOME") or os.path.expanduser("~"), ".claude", "projects"),
               legacy_root=workspace.legacy_root(env), lane=conf.get("lane"))
