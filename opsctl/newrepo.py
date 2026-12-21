"""A new private GitHub repo for a job that needs one, under the lane's own account (settings github.default).

The only GitHub writes are `POST user/repos` and, when the new repo's default branch is not main, that branch's
rename. An existing repo is never changed.
"""
import re
from urllib.parse import quote

from opsctl import accounts, agents, claude
from opsctl.proof import Refused

PREFIX = "NEW REPO"
_NAME = re.compile(r"[A-Za-z0-9._-]{1,100}")
_CONSOLE_YES = re.compile(r'yes: "[^"\n]*[^"\s][^"\n]*"', re.I)


def full_name(raw, login):
    """<login>/<name> for a name or owner/name under login (github.default). Raises Refused."""
    if not login:
        raise Refused("no GitHub login is set as github.default in the settings: no account to create a repo in")
    owner, slash, name = raw.rpartition("/")
    if slash and owner.lower() != login.lower():
        raise Refused("%r is not under this lane's own account %s" % (raw, login))
    if not _NAME.fullmatch(name) or not claude.bare_name(name) or ".." in name or name.lower().endswith(".git"):
        raise Refused("bad repo name %r: 1 to 100 of A-Za-z0-9._-, not starting with . or -, no .. and no .git at the "
                      "end" % name)
    return "%s/%s" % (login, name)


def reserved(text):
    """Whether text is a new-repo question: only `opsctl job new-repo ask` posts one and only the owner answers it."""
    return str(text or "").lstrip().upper().startswith(PREFIX)


def _question_start(full):
    return "%s: create the private GitHub repo %s? " % (PREFIX, full)


def question(full, why):
    return '%s%s Answer "yes" to approve this exact name, or give another name.' % (_question_start(full), why)


def _questions(job, full):
    return [q for q in job.get("questions") or [] if q.get("audience") == "owner"
            and str(q.get("text") or "").startswith(_question_start(full))]


def is_open(job, full):
    return any(q.get("answer") is None for q in _questions(job, full))


def _approves(q, full, lane, sites):
    """Whether the answer is the owner's plain yes; the lane's console relays the owner, so it must quote them."""
    who, answer = str(q.get("answered_by") or ""), q["answer"].strip()
    if who == "console:%s" % lane:
        return bool(_CONSOLE_YES.fullmatch(answer))
    if not who.startswith(("person:", "mcp:")) and who not in {"service:" + s for s in sites}:
        return False
    owner, name = map(re.escape, full.split("/"))
    return bool(re.fullmatch(r"(yes|approved?|ok|go ahead)([,:]? (%s/)?%s)?[.,!]*" % (owner, name), answer, re.I))


def approval(job, full, env):
    """The owner's question about full whose newest answer approves it. Raises Refused."""
    answered = [q for q in _questions(job, full) if q.get("answer") is not None]
    newest = max(reversed(answered), key=lambda q: q["answered_at"], default=None)
    if newest is None or not _approves(newest, full, job.get("lane"), agents._owner_sites(env)):
        raise Refused("the owner has not approved %s (%s): ask with `opsctl job new-repo ask --name %s`" % (
            full, "no answered question for it" if newest is None else "the newest answer, to question %s by %s, is no "
            "plain yes from the owner" % (newest["id"], newest.get("answered_by")), full))
    return newest


def _look_up(gh, full):
    """(gh's env for full's account, whether full is on GitHub). Raises Refused."""
    if gh.login_for(full).lower() != gh.default_login.lower():
        raise Refused("the settings map %s to the account %s, not to github.default %s"
                      % (full, gh.login_for(full), gh.default_login))
    try:
        _, overlay = gh.env_for(full)
        env = dict(accounts.without_token(gh.env), **overlay)
        return env, gh.repo_exists(full, env)
    except accounts.AccountError as e:
        raise Refused(str(e))


def check_free(gh, full):
    """Raises Refused when a repo has that name or GitHub does not say."""
    if _look_up(gh, full)[1]:
        raise Refused("%s already exists on GitHub" % full)


def _is_private(repo, full):
    return repo.get("private") is True and str(repo.get("full_name")).lower() == full.lower()


def create(gh, full, jid, before_post=lambda: None):
    """Create full with a first commit on main: {url, sha}. A repo an earlier run of job jid made is finished, not
    made again. Refused: nothing was sent. AccountError: GitHub said no, or gave something else than asked for. An
    error raised by before_post stops the creation."""
    env, exists = _look_up(gh, full)
    marker = "Created by opsctl job " + jid
    if exists:
        repo = gh.api(env, "repos/" + full)
        if not _is_private(repo, full) or repo.get("description") != marker:
            raise Refused("%s already exists on GitHub and is not one this job created" % full)
    else:
        before_post()
        repo = gh.api(env, "-X", "POST", "user/repos", "-f", "name=" + full.split("/", 1)[1], "-F", "private=true",
                      "-F", "auto_init=true", "-f", "description=" + marker)
        if not _is_private(repo, full):
            raise accounts.AccountError("GitHub answered with %s (private: %s) instead of the private repo %s; nothing "
                                        "more was changed" % (repo.get("full_name"), repo.get("private"), full))
    branch = repo["default_branch"]
    if branch != "main":
        gh.api(env, "-X", "POST", "repos/%s/branches/%s/rename" % (full, quote(branch, safe="")), "-f", "new_name=main")
    return {"url": repo["html_url"], "sha": gh.api(env, "repos/%s/commits/main" % full)["sha"]}
