"""`opsctl branch-repair --command ID --repair ID`: moves a job's own branch ops/<job id> of one repo back to a commit, once the
owner approved it on the site (hub docs, API).

The listener starts it for a claimed `branch_repair` command; no agent has a part in it. It takes the facts from the hub,
and only while the hub holds them as approved for that command. It reads everything again from GitHub in a temporary bare clone and pushes only when the branch, the target
and the commits that would go are the ones the owner was shown. `opsctl job owner-action branch-repair` files the
request with the same plan(). A request of kind delete goes to opsctl/ref_delete.py.
"""
import argparse
import contextlib
import os
import subprocess
import sys
import tempfile

from opsctl import ci, claude, settings, workspace
from opsctl.accounts import AccountError, GitHub
from opsctl.connections import scrub
from opsctl.proof import Refused

GIT_TIMEOUT = 240
GH_TIMEOUT = 60
MAX_COMMITS = 50    # the hub's limit, and what an owner can read
MAX_SUBJECT = 100


class Outdated(Exception):
    """The branch is no longer as the owner was shown."""


ERRORS = (Refused, AccountError, claude.RepoError, workspace.WorkspaceError, settings.SettingsError, OSError)


class Clone:
    """A bare clone of repo: `git` in it, and `gh`, as that repo's GitHub account."""

    def __init__(self, folder, repo, env, url, full=False):
        self.folder, self.repo, self.env = folder, repo, env
        part = [] if full else ["--filter=blob:none"]
        rc, _, err = self.run(["git", "clone", "-q", "--bare", *part, url, folder])
        if rc != 0:
            raise Refused("cannot clone %s: %s" % (repo, err))

    def run(self, argv, timeout=GIT_TIMEOUT):
        """(exit code, stdout, stderr)"""
        try:
            p = subprocess.run(argv, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               errors="replace", timeout=timeout)
        except (OSError, subprocess.SubprocessError) as e:
            return 127, "", scrub(e)
        return p.returncode, (p.stdout or "").strip(), scrub(p.stderr or "")

    def git(self, *args):
        return self.run(["git", "--git-dir", self.folder, *args])

    def out(self, *args):
        rc, out, err = self.git(*args)
        if rc != 0:
            raise Refused("git %s failed: %s" % (args[0], err))
        return out

    def is_ancestor(self, a, b):
        rc, _, err = self.git("merge-base", "--is-ancestor", a, b)
        if rc not in (0, 1):
            raise Refused("git merge-base failed: %s" % err)
        return rc == 0

    def remote_tip(self, branch):
        """The branch's commit on GitHub now, or None when it has none."""
        return (self.out("ls-remote", "origin", "refs/heads/" + branch).split() or [None])[0]

    def pr(self, branch, state):
        """The url of a PR from the branch in that state (OPEN, MERGED), or None."""
        rc, out, err = self.run(["gh", *ci.list_argv(self.repo, branch)], GH_TIMEOUT)
        try:
            prs = ci.read_list(out if rc == 0 else "", branch, [self.repo])
        except ValueError:
            raise Refused("cannot list the PRs of %s: %s" % (self.repo, err or "gh gave no list"))
        return next((url for url, (s, _, _) in prs.items() if s == state), None)


def branch_of(job_id):
    return "ops/" + workspace.job_id(job_id)


@contextlib.contextmanager
def clone(repo, env, url=workspace.repo_url, full=False):
    repo = claude.parse_repo(repo)
    account = GitHub(settings.load(env)["github"], env).child_env(repo, ci.without_tokens(env))
    with tempfile.TemporaryDirectory(prefix="opsctl-repair-") as d:
        yield Clone(os.path.join(d, "repo.git"), repo, dict(account, GIT_TERMINAL_PROMPT="0"), url(repo), full)


def plan(c, branch, target, shown_tip=None):
    """(tip, target, the commits that would go) of moving branch back to target. Refused when the move is not allowed;
    Outdated when the tip is not shown_tip."""
    tip = c.remote_tip(branch)
    if shown_tip and tip != shown_tip:
        raise Outdated("the branch %s, not at %s" % ("is at %s now" % tip[:12] if tip else "is gone", shown_tip[:12]))
    if tip is None:
        raise Refused("%s has no branch %s" % (c.repo, branch))
    rc, full, _ = c.git("rev-parse", "--verify", "-q", target + "^{commit}")
    if rc != 0 or not c.is_ancestor(full, tip):
        raise Refused("%s is not a commit of this branch" % target[:12])
    if full == tip:
        raise Refused("the branch is at %s already" % full[:12])
    if c.is_ancestor(full, "HEAD") and full not in c.out("merge-base", "--all", "HEAD", tip).split():
        raise Refused("%s is older than the commit where this branch left the default branch" % full[:12])
    commits = []
    for row in c.out("log", "-z", "--format=%H %s", "%s..%s" % (full, tip)).split("\0")[:-1]:
        sha, _, subject = row.partition(" ")
        commits.append({"sha": sha, "subject": "".join(x for x in subject if x.isprintable())[:MAX_SUBJECT]})
    if len(commits) > MAX_COMMITS:
        raise Refused("%d commits would go, more than the %d an owner can check" % (len(commits), MAX_COMMITS))
    pr = c.pr(branch, "MERGED")
    if pr:
        raise Refused("PR #%s was merged from this branch" % pr.rsplit("/", 1)[1])
    return tip, full, commits


def approved(r, repair_id, command_id, any_state=False):
    """r, the hub's answer, when it is a request the owner approved for this command and that still runs (any_state:
    or that ended since). Refused for any other answer."""
    if (not isinstance(r, dict) or (r.get("id"), r.get("command_id")) != (repair_id, command_id)
            or not (any_state or r.get("state") == "running")):
        raise Refused("the hub holds no approved branch repair %s for command %s" % (repair_id, command_id))
    return r


def repair(facts, env, url=workspace.repo_url):
    """(state, note) for the hub: done, outdated (the branch is not as shown) or failed. The hub redacts long names in a
    note, so it names neither the repo nor the branch: the site shows them."""
    try:
        branch = branch_of(facts["job_id"])
        tip, target, ref = facts["tip"], facts["target"], "refs/heads/" + branch
        with clone(facts["repo"], env, url) as c:
            if c.remote_tip(branch) == target:
                return "done", "the branch is at %s" % target[:12]
            commits = plan(c, branch, target, tip)[2]
            if commits != facts["commits"]:
                raise Refused("the commits that would go are not the ones shown")
            _, _, err = c.git("push", "-q", "--force-with-lease=%s:%s" % (ref, tip), "origin", "%s:%s" % (target, ref))
            now = c.remote_tip(branch)
            if now == target:
                return "done", "the branch moved from %s to %s" % (tip[:12], target[:12])
            if now == tip:
                raise Refused("GitHub refused the push: %s" % err)
            raise Outdated("the branch is at %s now" % (now[:12] if now else "no commit"))
    except Outdated as e:
        return "outdated", str(e)
    except ERRORS as e:
        return "failed", scrub(e)


def main(argv, env=None, hub=None, err=None, url=workspace.repo_url):
    from opsctl import config
    from opsctl.hub import CliHub, HubError
    p = argparse.ArgumentParser(prog="opsctl branch-repair", description=__doc__.split("\n")[0])
    p.add_argument("--command", required=True, help="the hub branch_repair command this run answers")
    p.add_argument("--repair", required=True, help="the branch repair request the owner approved")
    a = p.parse_args(argv)
    env, err = dict(os.environ if env is None else env), err or sys.stderr
    hub = hub or CliHub(cli=config.hub_cli(env), env=env)
    try:
        facts = hub.branch_repair(a.repair)
        if isinstance(facts, dict) and facts.get("kind") == "delete":
            from opsctl import ref_delete
            return ref_delete.run(a.repair, a.command, env, hub, err, url)
        approved(facts, a.repair, a.command)
    except (Refused, HubError) as e:
        err.write("opsctl branch-repair: nothing pushed: %s\n" % scrub(e))
        return 1
    state, note = repair(facts, env, url)
    err.write("opsctl branch-repair: %s: %s\n" % (state, note))
    try:
        hub.branch_repair_result(a.repair, state, note)
    except HubError as e:
        err.write("opsctl branch-repair: result not sent: %s\n" % scrub(e))
        return 1
    return 0 if state == "done" else 1
