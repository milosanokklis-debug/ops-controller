"""A new private GitHub repo for a job that needs one, under the lane's own account (settings github.default).

The only GitHub writes are `POST user/repos` and, when the new repo's default branch is not main, that branch's
rename. An existing repo is never changed.
"""
import re
from urllib.parse import quote

from opsctl import accounts, claude
from opsctl.proof import Refused

_NAME = re.compile(r"[A-Za-z0-9._-]{1,100}")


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


def _free(gh, full):
    """gh's env for full's account, when no repo has that name. Raises Refused."""
    if gh.login_for(full).lower() != gh.default_login.lower():
        raise Refused("the settings map %s to the account %s, not to github.default %s"
                      % (full, gh.login_for(full), gh.default_login))
    try:
        _, overlay = gh.env_for(full)
        env = dict(accounts.without_token(gh.env), **overlay)
        exists = gh.repo_exists(full, env)
    except accounts.AccountError as e:
        raise Refused(str(e))
    if exists:
        raise Refused("%s already exists on GitHub" % full)
    return env


def create(gh, full, jid):
    """Create full with a first commit on main: {full, url, sha}. Refused: nothing was sent. AccountError: GitHub said
    no, or gave something else than asked for."""
    env = _free(gh, full)
    repo = gh.api(env, "-X", "POST", "user/repos", "-f", "name=" + full.split("/", 1)[1], "-F", "private=true",
                  "-F", "auto_init=true", "-f", "description=Created by opsctl job " + jid)
    if repo.get("private") is not True or str(repo.get("full_name")).lower() != full.lower():
        raise accounts.AccountError("GitHub answered with %s (private: %s) instead of the private repo %s; nothing "
                                    "more was changed" % (repo.get("full_name"), repo.get("private"), full))
    branch = repo["default_branch"]
    if branch != "main":
        gh.api(env, "-X", "POST", "repos/%s/branches/%s/rename" % (full, quote(branch, safe="")), "-f", "new_name=main")
    return {"full": full, "url": repo["html_url"], "sha": gh.api(env, "repos/%s/commits/main" % full)["sha"]}
