"""Which jobs of an AI-managed project are risky, so that QA Kevin reviews their PRs (opsctl/qa.py `why`)."""
import re

from opsctl import gate, handoff

UNREAD = "the changed files cannot be read"
_LINE = re.compile(r"(?im)^[ \t>*_-]*risky[*_]*[ \t]*:[ \t*_]*yes\b[ \t*_]*(.*)$")
_CI = re.compile(r"\.github/|scripts/verify\.sh$")
_MIGRATION = re.compile(r"(?i)(^|/)migrations?/|\.sql$")
_PASSIVE = re.compile(r"(?i)\.(md|css|scss|svg|png|jpe?g|gif|webp|ico|woff2?)$")  # nothing in it runs
_DESIGN = {"design", "theme", "themes", "style", "styles"}
# A kind of change and the words of a path that name it (a word: split at case, digits and punctuation).
_KINDS = (
    ("sign-in", "auth authentication authorization oauth sso login logout signin signout signup session sessions password "
                "passwords passkey passkeys permission permissions access authn authz authenticate authenticator authorize "
                "authorizer acl role roles mfa totp webauthn jwt cookie cookies csrf cors rbac middleware"),
    ("secrets", "secret secrets credential credentials token tokens crypto encryption vault env pem keystore gitleaks "
                "apikey apikeys"),
    ("data change", "migration migrations migrate backfill schema prisma db database sql delete deletion destroy purge erase wipe "
                    "retention backup backups restore"),
    ("money", "money billing payment payments payout checkout stripe invoice invoices refund refunds price prices pricing "
              "subscription subscriptions wallet"),
)
_WORDS = {w: kind for kind, words in _KINDS for w in words.split()}
_PAIRS = {"sign in": "signin", "sign out": "signout", "sign up": "signup", "log in": "login", "api key": "apikey",
          "api keys": "apikeys"}


def _of_path(path):
    """The kind of risk a changed path names, or None."""
    if _CI.match(path):
        return "CI"
    if _MIGRATION.search(path):
        return "data change"
    if _PASSIVE.search(path):
        return None
    words = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", path)
    words = [w.lower() for w in words]
    words += [_PAIRS[p] for p in map(" ".join, zip(words, words[1:])) if p in _PAIRS]
    if _DESIGN & set(words):  # design tokens
        words = [w for w in words if w not in ("token", "tokens")]
    return next((_WORDS[w] for w in words if w in _WORDS), None)


def reason(job, paths):
    """Why the job's PRs are risky, or None. paths: every file they change; None when that cannot be read."""
    if gate.mode(job) == "critical":
        return "the job is critical"
    said = _LINE.search(handoff._unfenced((job or {}).get("handoff") or ""))
    if said:
        return ("its handoff says risky %s" % said.group(1)).strip()[:300]
    if paths is None:
        return UNREAD
    return next(("%s: %s" % (kind, p) for p in paths for kind in [_of_path(p)] if kind), None)
