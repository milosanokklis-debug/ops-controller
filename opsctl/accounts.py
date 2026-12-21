"""Which GitHub account a job uses, from the settings' github map (account names only), and its credential.

The token comes from `gh auth token --user <login>` (gh's own keyring) at job start, is checked with
`gh api user`, and goes only into that job's child env as GH_TOKEN, with git config env that makes git use
`gh auth git-credential` for github.com (gh's helper prefers GH_TOKEN). It is never in argv, state.json or a note.
A mapped account that is not logged in fails the job; there is no fallback to another account.
"""
import json
import subprocess

from opsctl import claude

TIMEOUT = 20
HELPER_KEY = "credential.https://github.com.helper"


class AccountError(Exception):
    pass


def _norm(repo):
    try:
        return claude.parse_repo(repo).lower()
    except claude.RepoError:
        return str(repo or "").strip().lower()


def account_for(github, repo):
    """The login for repo: an exact owner/repo entry, else owner/*, else the default, else None."""
    if not isinstance(github, dict):
        return None
    amap = {str(k).lower(): v for k, v in (github.get("accounts") or {}).items()}
    r = _norm(repo)
    if r in amap:
        return amap[r]
    owner = r.split("/", 1)[0]
    if owner + "/*" in amap:
        return amap[owner + "/*"]
    return github.get("default") or None


def has_entry(github, repo):
    """True when github.accounts names repo itself (owner/name) or its owner (owner/*); the default does not count."""
    if not isinstance(github, dict):
        return False
    amap = {str(k).lower() for k in (github.get("accounts") or {})}
    r = _norm(repo)
    return r in amap or r.split("/", 1)[0] + "/*" in amap


def _lookup(env):
    """env without GH_TOKEN and GITHUB_TOKEN: an inherited token would answer for any --user."""
    return {k: v for k, v in env.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN")}


def git_helper_env(env):
    """GIT_CONFIG_* entries (appended to any already set) that reset the github.com credential helper to gh's."""
    out = {}
    try:
        n = int(env.get("GIT_CONFIG_COUNT") or 0)
    except ValueError:
        n = 0
    for i, value in enumerate(("", "!gh auth git-credential")):
        out["GIT_CONFIG_KEY_%d" % (n + i)] = HELPER_KEY
        out["GIT_CONFIG_VALUE_%d" % (n + i)] = value
    out["GIT_CONFIG_COUNT"] = str(n + 2)
    return out


class GitHub:
    def __init__(self, github, env, run=subprocess.run):
        self.github, self.env, self.run = github, dict(env), run

    @property
    def default_login(self):
        """The lane's GitHub login (settings github.default): the owner of a job repo given as a bare name."""
        d = self.github.get("default") if isinstance(self.github, dict) else None
        return d if isinstance(d, str) and d else None

    def _gh(self, args, env):
        try:
            p = self.run(["gh"] + args, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                         timeout=TIMEOUT)
        except (OSError, subprocess.SubprocessError) as e:
            return 1, "", str(e)
        err = " ".join((p.stderr or "").split())
        if env.get("GH_TOKEN"):
            err = err.replace(env["GH_TOKEN"], "[redacted]")
        return p.returncode, (p.stdout or "").strip(), err[:200]

    def login_for(self, repo):
        """The login settings map repo to, or None. No gh call."""
        return account_for(self.github, repo)

    def env_for(self, repo, base=None):
        """(login, env overlay) for repo; (None, {}) when nothing maps it. Raises AccountError."""
        login = account_for(self.github, repo)
        if not login:
            return None, {}
        lookup = _lookup(base if base is not None else self.env)
        overlay = {"GH_TOKEN": self._token(login, lookup, _norm(repo))}
        overlay.update(git_helper_env(lookup))
        return login, overlay

    def child_env(self, repo, base=None):
        """The whole env of a process that works on repo: base with only repo's account token. Raises AccountError."""
        base = base if base is not None else self.env
        return dict(_lookup(base), **self.env_for(repo, base)[1])

    def _token(self, login, lookup, mapped):
        """login's gh token, checked with `gh api user`. Raises AccountError."""
        rc, tok, err = self._gh(["auth", "token", "--hostname", "github.com", "--user", login], lookup)
        if rc != 0 or not tok or "\n" in tok:
            raise AccountError("GitHub account %s (mapped for %s) is not logged in on this device: run "
                               "`gh auth login` as %s (%s)" % (login, mapped, login, err or "no token"))
        rc, who, err = self._gh(["api", "user", "--jq", ".login"], dict(lookup, GH_TOKEN=tok))
        if rc != 0 or who.lower() != login.lower():
            raise AccountError("the gh token for %s (mapped for %s) belongs to %s, not %s" % (
                login, mapped, who or "nobody (%s)" % (err or "gh api user failed"), login))
        return tok

    def check(self, login):
        """None when login's gh token works on this device, else why. The token never leaves this method."""
        try:
            self._token(login, _lookup(self.env), "the settings github map")
        except AccountError as e:
            return str(e)
        return None

    def known_owner(self, repo):
        """True when repo's owner is github.default or github.accounts has an entry for it."""
        owner = _norm(repo).split("/", 1)[0]
        return owner == (self.default_login or "").lower() or has_entry(self.github, repo)

    def repo_exists(self, repo, env):
        """Whether owner/name is on GitHub as env's gh sees it. Only a 404 is False; any other failure raises."""
        rc, _, err = self._gh(["api", "repos/%s" % _norm(repo), "--jq", ".full_name"], env)
        if rc == 0:
            return True
        if "HTTP 404" in err:
            return False
        raise AccountError("cannot tell whether %s exists on GitHub: %s" % (_norm(repo), err or "gh api failed"))

    def api(self, env, *args):
        """The JSON object `gh api <args>` answers with. Raises AccountError with GitHub's error."""
        rc, out, err = self._gh(["api", *args], env)
        try:
            body = json.loads(out) if rc == 0 else None
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise AccountError("GitHub refused `gh api %s`: %s" % (" ".join(args[:3]), err or "no JSON in the answer"))
        return body
