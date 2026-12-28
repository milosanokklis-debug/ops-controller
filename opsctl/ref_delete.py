"""A deletion the owner approved on the site: one branch or deleted/ tag of one repo, at one commit (hub docs, API).

`opsctl job owner-action ref-delete` files the request with ask(). `opsctl branch-repair` runs it once the owner approved
it; no agent has a part in that. Before the one push it writes a git bundle of the ref to <state dir>/ref-backups/ and
checks that an empty repo gets the commit back from it. That backup is on this device only and may hold private text:
nothing copies it. The commits that go are listed in <state dir>/removed-commits, and the cleaner and the sweep never
put a listed one back on GitHub under a deleted/ tag.
A <repair>@<command>.run file next to the backups stands for a run whose result the hub does not have yet; the
listener starts it again when it starts itself and with the next command it claims (opsctl/listen/updates.py).
"""
import contextlib
import fcntl
import glob
import hashlib
import os
import re
import tempfile

from opsctl import branch_repair, config, instance, workspace
from opsctl.branch_repair import ERRORS, Outdated
from opsctl.connections import scrub
from opsctl.hub import HubError
from opsctl.proof import Refused

MAX_OTHERS = 50      # the hub's limit
RUN_MAX_AGE = 7 * 86400  # long enough for a device that was off over a weekend


class BadBackup(Refused):
    pass


def backup_dir(sd):
    return os.path.join(sd, "ref-backups")


def removed_file(sd):
    return os.path.join(sd, "removed-commits")


def removed(sd, env):
    """The commits that approved deletions took off GitHub, by this instance and the others of this user."""
    out = set()
    for d in [sd] + instance.sibling_state_dirs(env):
        try:
            with open(removed_file(d)) as f:
                out.update(f.read().split())
        except FileNotFoundError:
            pass
    return out


def unfinished(sd, now):
    """[(repair id, command id)] of the runs the hub has no result of."""
    out = []
    for p in glob.glob(os.path.join(backup_dir(sd), "*@*.run")):
        with contextlib.suppress(FileNotFoundError):  # it ended just now
            if now - os.path.getmtime(p) < RUN_MAX_AGE:
                out.append(tuple(os.path.basename(p)[:-len(".run")].split("@")))
    return out


def remote_ref(c, ref):
    """The object ref holds on GitHub now, or None when it is gone. Refused for a ref that is never deleted."""
    head = default = None
    for line in c.out("ls-remote", "--symref", "origin", "HEAD", ref).splitlines():
        value, _, name = line.partition("\t")
        if name == "HEAD" and value.startswith("ref: "):
            default = value[len("ref: "):]
        elif name == ref:
            head = value
    if not default:
        raise Refused("cannot read the default branch")
    if (not ref.startswith(("refs/heads/", "refs/tags/deleted/")) or c.git("check-ref-format", ref)[0] != 0
            or ref == default or ref.lower() in ("refs/heads/main", "refs/heads/master")):
        raise Refused("this ref is never deleted: only a branch other than the default one, or a deleted/ tag")
    return head


def ask(c, ref, commit):
    """What the hub needs to ask the owner for the deletion of ref, read from GitHub. Refused when ref does not lead to
    commit. Names and numbers only: the commit's message and files may hold what has to go."""
    tip = remote_ref(c, ref)
    if tip is None:
        raise Refused("%s has no %s" % (c.repo, ref))
    if c.out("rev-parse", "--verify", ref) != tip:
        raise Refused("%s moved just now; look again" % ref)
    at = c.out("rev-parse", "--verify", ref + "^{commit}")
    if at != commit:
        raise Refused("%s is at %s, not at %s" % (ref, at[:12], commit[:12]))
    c.out("fetch", "-q", "origin", "+refs/pull/*:refs/pull/*")
    others = [r for r in c.out("for-each-ref", "--contains", commit, "--format=%(refname)").splitlines() if r != ref]
    branch = ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else None
    return {"kind": "delete", "repo": c.repo, "ref": ref, "tip": tip, "commit": commit,
            "default_branch": c.out("symbolic-ref", "--short", "HEAD"), "others": others[:MAX_OTHERS],
            "others_total": len(others), "pull": c.pr(branch, "OPEN") if branch else None,
            "commit_count": int(c.out("rev-list", "--count", commit, "--not", "HEAD")),
            "commit_date": c.out("log", "-1", "--format=%cI", commit)}


def check_backup(c, path, ref, tip, commit):
    """The sha256 of the bundle at path, once an empty repo got ref at tip, commit and all they need from it. BadBackup
    when it does not; OSError when that cannot be checked now."""
    with tempfile.TemporaryDirectory(prefix="opsctl-repair-") as d:
        for args in (["init", "-q", "--bare"], ["fetch", "-q", path, "%s:%s" % (ref, ref)], ["fsck", "--full"]):
            rc, _, err = c.run(["git", "--git-dir", d, *args])
            if rc == 127 or rc < 0 or "No space left" in err:  # git did not run, took too long or was cut short
                raise OSError(err)
            if rc != 0:
                raise BadBackup("the backup is not good: git %s: %s" % (args[0], err))
        got = [c.run(["git", "--git-dir", d, "rev-parse", "--verify", ref + x])[1] for x in ("", "^{commit}")]
    if got != [tip, commit]:
        raise BadBackup("the backup is not good: it does not hold the approved commit")
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save_backup(c, path, ref, tip, commit):
    """Writes and checks the bundle; it gets its name, and with it the right to push, only once it is good."""
    part = path + ".part"
    _drop(part, part + ".lock")  # a killed run left them
    try:
        c.out("bundle", "create", "-q", part, ref)
        os.chmod(part, 0o600)
        sha = check_backup(c, part, ref, tip, commit)
        _sync(part)
        os.replace(part, path)
    finally:
        _drop(part, part + ".lock")  # they may hold the private text; a killed git leaves its lock file
    _sync(os.path.dirname(path))
    return sha


def _drop(*paths):
    for p in paths:
        with contextlib.suppress(FileNotFoundError):
            os.remove(p)


def _sync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def remember(sd, shas):
    fd = os.open(removed_file(sd), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write("".join(s + "\n" for s in shas))
        f.flush()
        os.fsync(f.fileno())


def delete(facts, env, url, may_push):
    """(state, note, backup) for the hub, as branch_repair.repair; state None: a push may have gone out and this run
    could not see what came of it, so a later run has to look again. may_push() is asked right before the push."""
    ref, tip, commit = facts["ref"], facts["tip"], facts["commit"]
    sd = config.state_dir(env)
    path = os.path.join(backup_dir(sd), workspace.job_id(facts["id"]) + ".bundle")
    unsure = earlier = os.path.exists(path)  # an earlier run came as far as its push, which may still go through

    def moved(now):
        return Outdated("it is at %s now, not at %s" % (now[:12], tip[:12]))

    def done(sha):
        return "done", "deleted at %s after a checked backup" % tip[:12], {"backup_path": path, "backup_sha256": sha}
    now = tip
    try:
        with branch_repair.clone(facts["repo"], env, url, full=True) as c:
            now = remote_ref(c, ref)
            if now is None:
                if not unsure:
                    raise Refused("it was gone already, and this device has no backup of it")
                return done(check_backup(c, path, ref, tip, commit))
            if now != tip:
                raise moved(now)
            if c.out("rev-parse", "--verify", ref + "^{commit}") != commit:
                raise Refused("it does not lead to the approved commit %s" % commit[:12])
            stays = True  # GitHub keeps the ref: no need for a backup that may hold the private text
            try:
                sha = save_backup(c, path, ref, tip, commit)
                if not may_push():
                    unsure = False
                    raise Refused("the approval is over; nothing was deleted by this run")
                if not c.is_ancestor(commit, "HEAD"):  # what stays on the default branch is not removed
                    remember(sd, [commit] + c.out("rev-list", commit, "--not", "--exclude=" + ref, "--all").split())
                unsure, stays = True, False
                _, out, err = c.git("push", "-q", "--porcelain", "--force-with-lease=%s:%s" % (ref, tip), "origin", ":" + ref)
                now = remote_ref(c, ref)
                stays = now == tip and bool(re.search(r"^!\t[^\t]*\t\[(remote )?rejected\]", out, re.M))
                if now == tip and not stays:  # a broken connection: GitHub may still carry it out
                    raise Refused("the push ended without a clear answer: %s" % err)
                unsure = False
            finally:
                if stays and not earlier:
                    _drop(path)
            if now is None:
                return done(sha)
            if stays:
                raise Refused("GitHub refused the deletion: %s" % err)
            raise moved(now)
    except Outdated as e:
        return "outdated", str(e), {}
    except ERRORS as e:
        gone_for_good = now is None and isinstance(e, BadBackup)
        return None if unsure and not gone_for_good else "failed", scrub(e), {}


def in_job(hub, facts):
    j = hub.job(facts["job_id"]) or {}
    return facts["repo"].lower() in [str(r).lower() for r in [j.get("repo")] + list(j.get("related_repos") or [])]


def run(repair_id, command_id, env, hub, err, url):
    """The exit code of one run: deletes, or finishes a run that died, and tells the hub."""
    folder = backup_dir(config.state_dir(env))
    os.makedirs(folder, mode=0o700, exist_ok=True)
    os.chmod(folder, 0o700)
    path = os.path.join(folder, "%s@%s.run" % (workspace.job_id(repair_id), workspace.job_id(command_id)))
    again = os.path.exists(path)

    def read():
        return branch_repair.approved(hub.branch_repair(repair_id), repair_id, command_id, any_state=again)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        facts = read()  # under the lock: another run may have ended it since
        if in_job(hub, facts):
            state, note, backup = delete(facts, env, url, may_push=lambda: read()["state"] == "running")
        else:
            state, note, backup = "failed", "the repo is not one of the job's", {}
        if state != "done" and os.path.exists(os.path.join(folder, facts["id"] + ".bundle")):
            note += "; a backup of the ref stays in ref-backups on this device"
        err.write("opsctl branch-repair: deletion %s: %s\n" % (state or "not known yet", note))
        if state is None:
            return 1
        hub.branch_repair_result(repair_id, state, note, **backup)
    except BlockingIOError:
        err.write("opsctl branch-repair: another run has this deletion\n")
        return 1
    except HubError as e:
        err.write("opsctl branch-repair: result not sent: %s\n" % scrub(e))
        if e.status not in (400, 404, 409):  # else the hub wants no result any more
            return 1
        state = None
    except Refused as e:
        err.write("opsctl branch-repair: nothing pushed: %s\n" % scrub(e))
        state = None
    finally:
        os.close(fd)
    _drop(path)
    return 0 if state == "done" else 1
