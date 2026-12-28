"""Fast fixes (hub v3.115): in an AI-managed project DevOps unblocks work with a small PR that the listener merges once CI
is green (listen/fast_fix.py), followed by a second PR that makes it permanent. What is too big or touches a forbidden
path is never pushed: it becomes one normal job of the project."""
import re

from opsctl import claude, jobcli
from opsctl.hub import HubError
from opsctl.jobcli import Refused, _git, _short

MAX_FILES, MAX_LINES = 5, 50
HUB = "v3.115"
MIGRATION_DIRS = {"migrations", "migrate", "alembic", "prisma"}
SECRET_WORDS = {"credential", "credentials", "token", "tokens"}
SIGN_IN_WORDS = {"auth", "authn", "authz", "login", "logout", "signin", "signup", "session", "sessions", "oauth", "oidc",
                 "sso", "passkey", "password", "jwt", "permission", "permissions"}
CI_DIRS = {".github", ".circleci", ".githooks", ".husky"}
CI_FILES = {"scripts/verify.sh", ".gitlab-ci.yml"}
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")


def _words(path):
    """The lowercase words of a path, split at / . - _ and camelCase, and each two neighbours as one (sign-in, passKey)."""
    words = [w.lower() for w in _WORD.findall(path)]
    return set(words) | {a + b for a, b in zip(words, words[1:])}


def forbidden(path):
    """The kind of forbidden path this is (migration, secret, sign-in, CI), None when a fast fix may change it."""
    low = path.lower()
    dirs = low.split("/")[:-1]
    if low.endswith(".sql") or MIGRATION_DIRS & _words(path.rpartition("/")[0]):
        return "migration"
    words = _words(path)
    if jobcli._protected(path) or low.endswith(".gitleaks.toml") or SECRET_WORDS & words:
        return "secret"
    if SIGN_IN_WORDS & words:
        return "sign-in"
    if CI_DIRS & set(dirs) or low in CI_FILES:
        return "CI"
    return None


def _numstat(top, *args):
    """[(added, deleted, path)] of a git log or diff; added is "-" for a binary file."""
    rc, text, err = _git(top, "-c", "core.quotepath=false", *args, "--no-renames", "--no-ext-diff", "--no-textconv",
                         "--numstat")
    if rc != 0:
        raise Refused("cannot read the changes: %s" % err)
    return [line.split("\t", 2) for line in text.splitlines() if line.count("\t") >= 2]


def _not_fast(top, base, sha, raw, sized=True):
    """Why these commits are no fast fix, one line per reason. Paths, binaries and links are judged in every commit that
    would be pushed, the size on what would be merged."""
    why = set()
    for line in raw.splitlines():
        meta, _, path = line.partition("\t")
        if not path:
            continue
        kind = "unreadable name" if path.startswith('"') else forbidden(path)
        if kind:
            why.add("%s: %s" % (kind, path))
        if meta.split()[1] in ("120000", "160000"):
            why.add("symlink or submodule: %s" % path)
    why |= {"binary file: %s" % path for added, _, path in _numstat(top, "log", "--format=", "origin/%s..%s" % (base, sha))
            if added == "-"}
    if sized:
        rows = _numstat(top, "diff", "origin/%s...%s" % (base, sha))
        lines = sum(int(n) for row in rows for n in row[:2] if n != "-")
        if len(rows) > MAX_FILES:
            why.add("%d files, at most %d: %s" % (len(rows), MAX_FILES, ", ".join(r[2] for r in rows)))
        if lines > MAX_LINES:
            why.add("%d changed lines, at most %d: %s" % (lines, MAX_LINES, ", ".join(r[2] for r in rows)))
    return sorted(why)


def project_of(hub, job):
    """The job's project when fast fixes exist there (active and AI-managed), else None."""
    p = hub.get_project(job["project_id"]) if job.get("project_id") else {}
    return p if p.get("mode") == "managed" and p.get("state") == "active" else None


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
    """fix-pr on a repo of a managed project is a fast fix. A hub without fast fixes keeps fix-pr."""
    job = jobcli._find(hub, jid) or {}
    p = project_of(hub, job)
    if p and "fast_fixes" in p and owns(p, job, repo, env):
        raise Refused("%s belongs to this AI-managed project, nothing pushed: use `opsctl job fast-fix open --dir <checkout> "
                      "--title <t> --reason <why>`" % repo)


def _log(hub, jid, text, out):
    out.write(text + "\n")
    try:
        hub.progress(jid, text)
    except HubError as e:
        out.write("opsctl job: progress not posted (hub said: %s)\n" % e)


def _normal_job(hub, jid, project, repo, topic, args, why, out):
    """The refused fix as one normal job of the project; run again, the hub answers with the same job."""
    prompt = ("DevOps wanted to push this as a fast fix for hub job %s, but it is not one, so it needs a normal job.\n\n"
              "Why the fix is needed: %s\n\nWhy it is no fast fix:\n%s" % (jid, args.reason, "\n".join("- " + w for w in why)))
    try:
        j = hub.create_project_job(project["id"], args.title, prompt, "pm:fast-fix-%s-%s" % (jid[:8], topic), repo=repo)
        said = "normal job %s has it" % j["id"]
    except HubError as e:
        said = "and the hub refused a normal job for it: %s" % e
    text = "devops: fast fix refused, nothing pushed (%s); %s" % ("; ".join(why), said)
    _log(hub, jid, text, out)
    return 2


def _pushed_pr(args, jid, top, repo, base, sha, branch, body, out):
    """Pushes sha to branch (plain, hooks on) and returns the URL of its ready PR (an open one is reused), else None."""
    from opsctl.agents import PR_URL
    rc, _, err = _git(top, "push", "-q", "-u", "origin", "%s:refs/heads/%s" % (sha, branch))
    if rc != 0:
        out.write("opsctl job: push of %s failed (never forced): %s\n" % (branch, err))
        return None
    rc, pr = args.gh(["pr", "list", "-R", repo, "--head", branch, "--base", base, "--state", "open", "--json", "url",
                      "-q", ".[0].url"])
    pr = pr.strip()
    if rc == 0 and PR_URL.fullmatch(pr):
        return pr
    rc, said = args.gh(["pr", "create", "-R", repo, "--base", base, "--head", branch, "--title", args.title, "--body",
                        "%s\n\nOpened by DevOps (opsctl) for hub job %s." % (body, jid)])
    pr = said.strip().splitlines()[-1] if said.strip() else ""
    if rc != 0 or not PR_URL.fullmatch(pr):
        out.write("opsctl job: %s is pushed but its PR was not opened, run the command again: %s\n" % (branch, _short(said)))
        return None
    return pr


def _too_old(out):
    out.write("opsctl job: hub too old for fast-fix (needs hub %s); nothing pushed\n" % HUB)
    return 1


def _started_by_pm(job):
    from opsctl.pmcli import PREFIX
    return any(f.get("kind") == "devops" and f.get("cleared_at") is None and str(f.get("reason") or "").startswith(PREFIX)
               for f in job.get("flags") or [])


def _open(hub, jid, args, env, out):
    top, branch = jobcli._checkout(args.dir)
    jobcli._not_installed(top, env, "fast-fix")
    if not jobcli.DEVOPS_BRANCH.match(branch):
        raise Refused("the checkout is on %r: a fast fix is pushed only from a branch devops/<short-topic>, never main"
                      % (branch or "a detached HEAD"))
    job = jobcli._find(hub, jid) or {}
    project = project_of(hub, job)
    if project is None:
        raise Refused("fast fixes exist only in an active AI-managed project; use `opsctl job fix-pr`")
    if "fast_fixes" not in project:
        return _too_old(out)
    repo = jobcli._fix_remote(top, env, hub, jid)
    if not owns(project, job, repo, env):
        raise Refused("%s is not a repo of this project; use `opsctl job fix-pr`" % repo)
    base, sha = jobcli._fetched(top, branch)
    why = _not_fast(top, base, sha, jobcli._fix_raw(top, branch, base, sha))
    if why:
        return _normal_job(hub, jid, project, repo, branch.split("/", 1)[1], args, why, out)
    pr = _pushed_pr(args, jid, top, repo, base, sha, branch, "Fast fix: %s" % args.reason, out)
    if not pr:
        return 1
    f = hub.open_fast_fix({"job_id": jid, "repo": repo, "reason": args.reason, "fast_pr": pr, "fast_sha": sha,
                           "starter": "pm" if _started_by_pm(job) else "devops"})
    if f["fast_sha"] != sha:
        f = hub.set_fast_fix(f["id"], {"fast_sha": sha})
    _log(hub, jid, "devops: fast fix %s: PR %s; the listener merges it when CI is green" % (f["id"], pr), out)
    return 0


OPS = {"open": _open}


def command(hub, jid, role, args, env, out):
    args.reason = jobcli._TOKEN.sub("[cut]", " ".join(args.reason.split()))
    if not 0 < len(args.reason) <= jobcli.REASON_MAX:
        raise Refused("--reason needs 1 to %d characters" % jobcli.REASON_MAX)
    return OPS[args.op](hub, jid, args, env, out)
