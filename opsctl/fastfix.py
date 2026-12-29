"""Fast fixes (hub v3.115): in an AI-managed project DevOps unblocks work with a small PR that the listener merges once CI
is green (listen/fast_fix.py), followed by a second PR that makes it permanent. What is too big or touches a forbidden
path is never pushed: it becomes one normal job of the project."""
import json
import re
import shutil
import subprocess
import tempfile

from opsctl import claude, jobcli, priorities
from opsctl.hub import HubError
from opsctl.jobcli import Refused, _git, _short

MAX_FILES, MAX_LINES = 5, 50
HUB = "v3.115"
MIGRATION_DIRS = {"migration", "migrations", "migrate", "alembic", "prisma"}
SECRET_WORDS = {"credential", "credentials", "token", "tokens", "secret", "secrets", "apikey", "apikeys", "privatekey",
                "privatekeys"}
SECRET_NAMES = re.compile(r"(^|/)(\.gitleaks[^/]*|\.(npm|net|pypi)rc|\.yarnrc[^/]*|\.dev\.vars[^/]*|[^/]*\.env(\.[^/]*)?|"
                          r"[^/]*\.tfvars(\.json)?|[^/]*service[-_]?account[^/]*)$")
SIGN_IN_WORDS = {"auth", "authn", "authz", "login", "logins", "logout", "signin", "signup", "session", "sessions", "oauth",
                 "oidc", "sso", "passkey", "passkeys", "password", "passwords", "jwt", "jwts", "permission", "permissions", "mfa"}
SIGN_IN_PARTS = re.compile("authenticat|authori[sz]|webauthn|nextauth(?!or)")
CI_DIRS = {".github", ".circleci", ".husky", ".buildkite", ".lefthook"}
CI_NAMES = re.compile(r"(^|/)(jenkinsfile|\.gitlab-ci\.yml|\.travis\.yml|(azure|bitbucket)-pipelines\.ya?ml|\.?lefthook(-local)?\.[a-z]+|"
                      r"\.pre-commit-config\.ya?ml)$")
GIT_HOOK = re.compile(r"(^|/)(\.?git[-_]?hooks?/|hooks/(.*/)?(pre|post|commit|prepare|applypatch|reference|sendemail|fsmonitor)-[^/]*$)")
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")


def _words(path):
    """The lowercase words of a path, split at / . - _ and camelCase, and each two neighbours as one (sign-in, passKey)."""
    words = [w.lower() for w in _WORD.findall(path)]
    return set(words) | {a + b for a, b in zip(words, words[1:])}


def forbidden(path):
    """The kind of forbidden path this is (migration, secret, sign-in, CI), None when a fast fix may change it."""
    low = path.lower()
    dirs = low.split("/")[:-1]
    if low.endswith((".sql", ".prisma")) or MIGRATION_DIRS & _words(path.rpartition("/")[0]):
        return "migration"
    words = _words(path)
    if jobcli._protected(path) or SECRET_NAMES.search(low) or SECRET_WORDS & words:
        return "secret"
    if SIGN_IN_WORDS & words or SIGN_IN_PARTS.search(low):
        return "sign-in"
    if CI_DIRS & set(dirs) or low == "scripts/verify.sh" or CI_NAMES.search(low) or GIT_HOOK.search(low):
        return "CI"
    return None


def _binary(top, blob):
    """Whether a blob holds a NUL byte. Read from the blob itself: .gitattributes can make a diff say otherwise."""
    p = subprocess.run(["git", "-C", top, "cat-file", "blob", blob], stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    if p.returncode != 0:
        raise Refused("cannot read the changes: no blob %s" % blob[:7])
    return b"\0" in p.stdout


def _numstat(top, span):
    """[(added, deleted, path)] of a diff; "-" for a file whose lines git does not count."""
    rc, text, err = _git(top, "-c", "core.quotepath=false", "diff", "--no-renames", "--ignore-submodules=none",
                         "--no-ext-diff", "--no-textconv", "--numstat", span)
    if rc != 0:
        raise Refused("cannot read the changes: %s" % err)
    return [line.split("\t", 2) for line in text.split("\n") if line]


def _not_fast(top, base, sha, raw, sized=True):
    """Why these commits are no fast fix, one line per reason. Paths, binaries and links are judged in every commit that
    would be pushed, the size on what would be merged."""
    if _git(top, "rev-parse", "--is-shallow-repository")[1] != "false":
        raise Refused("the checkout is shallow, so not every commit can be checked: `git fetch --unshallow` first")
    why = set()
    for line in raw.split("\n"):
        meta, _, path = line.partition("\t")
        if not path:
            continue
        kind = "unreadable name" if path.startswith('"') else forbidden(path)
        if kind:
            why.add("%s: %s" % (kind, path))
        mode, blob = meta.split()[1], meta.split()[3]
        if mode in ("120000", "160000"):
            why.add("symlink or submodule: %s" % path)
        elif mode != "000000" and _binary(top, blob):  # 000000: the file is deleted
            why.add("binary file: %s" % path)
    if sized:
        rows = _numstat(top, "origin/%s...%s" % (base, sha))
        lines = sum(int(n) for row in rows for n in row[:2] if n != "-")
        why |= {"binary file: %s" % path for added, _, path in rows if added == "-"}
        if len(rows) > MAX_FILES:
            why.add("%d files, at most %d: %s" % (len(rows), MAX_FILES, ", ".join(r[2] for r in rows)))
        if lines > MAX_LINES:
            why.add("%d changed lines, at most %d: %s" % (lines, MAX_LINES, ", ".join(r[2] for r in rows)))
    return sorted(why)


def project_of(hub, job):
    """The job's project when it is AI-managed, else None."""
    p = hub.get_project(job["project_id"]) if job.get("project_id") else {}
    return p if p.get("mode") == "managed" else None


def _must_be_active(project):
    if project.get("state") != "active":
        raise Refused("this AI-managed project is %s, nothing pushed: its repos get a fix only while it is active"
                      % project.get("state"))


def owns(project, job, repo, env):
    """Whether repo is one of the project's own: listed on it, on a section or on this job, as the hub judges it."""
    names = list(project.get("repos") or [])
    for x in [job] + list(project.get("sections") or []):
        names += [x.get("repo")] + list(x.get("related_repos") or [])
    owner = jobcli._owner(env)
    for n in names:
        try:
            if claude.parse_repo(n, owner=owner) == repo:
                return True
        except claude.RepoError:
            pass
    return False


def refuse_fix_pr(hub, jid, repo, env):
    """fix-pr on a repo of a managed project is a fast fix, and nothing at all while the project is not active. A hub
    without fast fixes keeps fix-pr."""
    job = jobcli._find(hub, jid) or {}
    p = project_of(hub, job)
    if p and "fast_fixes" in p and owns(p, job, repo, env):
        _must_be_active(p)
        raise Refused("%s belongs to this AI-managed project, nothing pushed: use `opsctl job fast-fix open --dir <checkout> "
                      "--title <t> --reason <why>`" % repo)


def _log(hub, jid, text, out):
    out.write(text + "\n")
    try:
        hub.progress(jid, text)
    except HubError as e:
        out.write("opsctl job: progress not posted (hub said: %s)\n" % e)


def _normal_job(hub, jid, project, repo, topic, title, reason, why, out):
    """The refused fix as one normal job of the project; run again, the hub answers with the same job."""
    prompt = ("DevOps wanted to push this as a fast fix for hub job %s, but it is not one, so it needs a normal job.\n\n"
              "Why the fix is needed: %s\n\nWhy it is no fast fix:\n%s" % (jid, reason, "\n".join("- " + w for w in why)))
    try:
        j = hub.create_project_job(project["id"], title, prompt, "pm:fast-fix-%s-%s" % (jid[:8], topic),
                                   priority=priorities.IMPORTANT, repo=repo)
        said = "normal job %s has it" % j["id"]
    except HubError as e:
        said = "and the hub refused a normal job for it: %s" % e
    text = "devops: fast fix refused, nothing pushed (%s); %s" % ("; ".join(why), said)
    _log(hub, jid, text, out)
    return 2


def _pushed_pr(gh, jid, top, repo, base, sha, branch, title, body, out):
    """Pushes sha to branch (plain, hooks on) and returns the URL of its ready PR (an open one is reused), else None."""
    from opsctl.agents import PR_URL
    rc, _, err = _git(top, "push", "-q", "-u", "origin", "%s:refs/heads/%s" % (sha, branch))
    if rc != 0:
        out.write("opsctl job: push of %s failed (never forced): %s\n" % (branch, err))
        return None
    rc, pr = gh(["pr", "list", "-R", repo, "--head", branch, "--base", base, "--state", "open", "--json", "url",
                      "-q", ".[0].url"])
    pr = pr.strip()
    if rc == 0 and PR_URL.fullmatch(pr):
        return pr
    rc, said = gh(["pr", "create", "-R", repo, "--base", base, "--head", branch, "--title", title, "--body",
                        "%s\n\nOpened by DevOps (opsctl) for hub job %s." % (body, jid)])
    pr = said.strip().splitlines()[-1] if said.strip() else ""
    if rc != 0 or not PR_URL.fullmatch(pr):
        out.write("opsctl job: %s is pushed but its PR was not opened, run the command again: %s\n" % (branch, _short(said)))
        return None
    return pr


def _started_by_pm(job):
    from opsctl.pmcli import PREFIX
    return any(f.get("kind") == "devops" and f.get("cleared_at") is None and str(f.get("reason") or "").startswith(PREFIX)
               for f in job.get("flags") or [])


def _devops_checkout(args, env):
    """(top, branch) of a checkout on devops/<topic> that no listener runs from."""
    top, branch = jobcli._checkout(args.dir)
    jobcli._not_installed(top, env, "fast-fix")
    if not jobcli.DEVOPS_BRANCH.match(branch):
        raise Refused("the checkout is on %r: a fast fix is pushed only from a branch devops/<short-topic>, never main"
                      % (branch or "a detached HEAD"))
    return top, branch


def _open(hub, jid, job, project, args, env, out):
    top, branch = _devops_checkout(args, env)
    repo = jobcli._fix_remote(top, env, hub, jid)
    if not owns(project, job, repo, env):
        raise Refused("%s is not a repo of this project; use `opsctl job fix-pr`" % repo)
    base, sha = jobcli._fetched(top, branch)
    why = _not_fast(top, base, sha, jobcli._fix_raw(top, branch, base, sha))
    if why:
        return _normal_job(hub, jid, project, repo, branch.split("/", 1)[1], args.title, args.reason, why, out)
    pr = _pushed_pr(args.gh, jid, top, repo, base, sha, branch, args.title, "Fast fix: %s" % args.reason, out)
    if not pr:
        return 1
    f = hub.open_fast_fix({"job_id": jid, "repo": repo, "reason": args.reason, "fast_pr": pr, "fast_sha": sha,
                           "starter": "pm" if _started_by_pm(job) else "devops"})
    if f["fast_sha"] != sha:
        f = hub.set_fast_fix(f["id"], {"fast_sha": sha})
    _log(hub, jid, "devops: fast fix %s: PR %s; the listener merges it when CI is green" % (f["id"], pr), out)
    return 0


def record(project, fix_id):
    """The project's fast fix whose fast PR may still get a permanent PR or an undo."""
    f = next((f for f in project["fast_fixes"] if f["id"] == fix_id), None)
    if f is None:
        raise Refused("no fast fix %s in this project" % fix_id)
    if f["state"] not in ("open", "merged"):
        raise Refused("fast fix %s is %s: make it a normal job" % (fix_id, f["state"]))
    return f


def _merge_commit(gh, pr):
    """The commit a merged PR made on its base, None while it is not merged."""
    rc, text = gh(["pr", "view", pr, "--json", "state,mergeCommit"])
    try:
        view = json.loads(text) if rc == 0 else None
        return view["mergeCommit"]["oid"] if view["state"] == "MERGED" else None
    except (ValueError, TypeError, KeyError):
        raise Refused("cannot read %s with gh: %s" % (pr, _short(text)))


def _merged(hub, gh, f):
    """The merge commit of the fast PR; the record follows when the listener has not seen the merge yet."""
    commit = _merge_commit(gh, f["fast_pr"])
    if commit is None:
        raise Refused("the fast PR %s is not merged, so there is nothing to follow up or undo; if it must go another way, "
                      "make it a normal job" % f["fast_pr"])
    if f["state"] == "open":
        hub.set_fast_fix(f["id"], {"state": "merged"})
    return commit


def _permanent(hub, jid, job, project, args, env, out):
    top, branch = _devops_checkout(args, env)
    f = record(project, args.id)
    if f["undo_pr"]:
        raise Refused("fast fix %s is being undone: %s" % (f["id"], f["undo_pr"]))
    repo = jobcli._fix_remote(top, env, hub, jid)
    if repo != f["repo"].lower():
        raise Refused("the fast fix is on %s, this checkout is %s" % (f["repo"], repo))
    _merged(hub, args.gh, f)
    base, sha = jobcli._fetched(top, branch)
    why = _not_fast(top, base, sha, jobcli._fix_raw(top, branch, base, sha), sized=False)
    if why:
        reason = "it makes fast fix %s permanent (%s: %s)" % (f["id"], f["fast_pr"], f["reason"])
        return _normal_job(hub, jid, project, repo, branch.split("/", 1)[1], args.title, reason, why, out)
    pr = _pushed_pr(args.gh, jid, top, repo, base, sha, branch, args.title,
                    "Makes the fast fix %s permanent: %s" % (f["fast_pr"], f["reason"]), out)
    if not pr:
        return 1
    hub.set_fast_fix(f["id"], {"permanent_pr": pr, "permanent_sha": sha})
    _log(hub, jid, "devops: fast fix %s has its permanent PR %s; the listener merges it when CI is green" % (f["id"], pr), out)
    return 0


def _reverted(top, base, commit, branch):
    """HEAD's sha on branch: the default branch with commit reverted. A branch that an earlier run pushed is used again
    when it holds exactly that revert."""
    def git(*args):
        rc, text, err = _git(top, *args)
        if rc != 0:
            raise Refused("%s cannot be undone by a plain revert, nothing pushed (%s): make it a normal job"
                          % (commit[:7], _short(err or text)))
        return text
    there = _git(top, "rev-parse", "--verify", "-q", "refs/remotes/origin/" + branch)[1]
    start = git("merge-base", there, "origin/" + base) if there else "origin/" + base
    git("switch", "-q", "--no-track", "-c", branch, start)
    mainline = ["-m", "1"] if len(git("rev-list", "--parents", "-n", "1", commit).split()) > 2 else []
    git("revert", "--no-edit", *mainline, commit)
    if not there:
        return git("rev-parse", "HEAD")
    if git("rev-parse", "HEAD^{tree}") != git("rev-parse", there + "^{tree}"):
        raise Refused("%s is on GitHub with other content, nothing pushed: make it a normal job" % branch)
    return there


def _undo(hub, jid, job, project, args, env, out):
    f = record(project, args.id)
    commit = _merged(hub, args.gh, f)
    def permanent():
        return f["permanent_pr"] and _merge_commit(args.gh, f["permanent_pr"])
    if permanent():
        raise Refused("the permanent PR %s is merged: make it a normal job" % f["permanent_pr"])
    # A fresh clone has no hooks of the repo switched on: it goes back to content main had, and CI judges it on the PR.
    top, branch = tempfile.mkdtemp(prefix="opsctl-undo-"), "devops/undo-" + f["id"][:8]
    try:
        rc, _, err = _git(".", "clone", "-q", "https://github.com/%s.git" % f["repo"], top)
        if rc != 0:
            raise Refused("cannot clone %s, nothing pushed: %s" % (f["repo"], err))
        base = jobcli._fix_base(top)
        sha = _reverted(top, base, commit, branch)
        pr = _pushed_pr(args.gh, jid, top, f["repo"], base, sha, branch, "Undo the fast fix %s" % f["fast_pr"].rsplit("/", 1)[1],
                        "Undoes %s: %s" % (f["fast_pr"], args.reason), out)
    finally:
        shutil.rmtree(top, ignore_errors=True)
    if not pr:
        return 1
    try:
        hub.set_fast_fix(f["id"], {"undo_pr": pr, "undo_sha": sha, "undo_reason": args.reason})
    except HubError:
        if not permanent():
            raise
    if permanent():
        raise Refused("the permanent PR %s was merged meanwhile: close %s and make it a normal job" % (f["permanent_pr"], pr))
    _log(hub, jid, "devops: fast fix %s is being undone by %s; the listener merges it when CI is green" % (f["id"], pr), out)
    return 0


OPS = {"open": _open, "permanent": _permanent, "undo": _undo}


def command(hub, jid, args, env, out):
    if args.op != "permanent":
        args.reason = jobcli._TOKEN.sub("[cut]", " ".join(args.reason.split()))
        if not 0 < len(args.reason) <= jobcli.REASON_MAX:
            raise Refused("--reason needs 1 to %d characters" % jobcli.REASON_MAX)
    job = jobcli._find(hub, jid) or {}
    project = project_of(hub, job)
    if project is None:
        raise Refused("fast fixes exist only in an AI-managed project; use `opsctl job fix-pr`")
    _must_be_active(project)
    if "fast_fixes" not in project:
        out.write("opsctl job: hub too old for fast-fix (needs hub %s); nothing pushed\n" % HUB)
        return 1
    return OPS[args.op](hub, jid, job, project, args, env, out)
