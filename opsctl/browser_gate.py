"""What the lane browser may do on a page: which pages need the owner, his yes for one write, and what is hidden.

A write is any request but GET and HEAD. It goes through once, after the owner answered `yes` to a question whose text
names exactly that button, page, form and request (Gate). The question text is the key: opsctl/browser_session.py asks
it, and the next session looks for it word for word.
"""
import base64
import datetime
import fcntl
import hashlib
import json
import os
import re
import urllib.parse

from opsctl import agents
from opsctl.hub import MAX_TEXT, HubError

SIGN_IN, CONFIRM = "HELPMEE (browser sign-in)", "HELPMEE (browser confirm)"
CONFIRM_MAX = 86400
STORE = "secrets.env"  # in ~/.config/ops: the lane's secret store that agents/devops.md names
FIELD_MAX = 80
HIMSELF = ": ask him to do this step himself"
# Rails and GitHub put new values in these on every page load, so two bodies are compared without them.
FRESH = re.compile(r"authenticity_token|timestamp|timestamp_secret|required_field_\w+")
_PASSWORD = re.compile("password|passwd|passphrase|passcode", re.I)
_WORD = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])")
_SETTING = re.compile(r'"?(on|off|true|false|null|[01]|enabled?|disabled?)?"?')

TOKEN = r"gh[pousr]_[A-Za-z0-9]{20,255}|github_pat_[A-Za-z0-9_]{20,255}"
# Also looks like a secret: any long run with a digit in it, and recovery codes such as 1a2b3-c4d5e.
SECRET = TOKEN + r"|(?=[A-Za-z_-]*[0-9])[A-Za-z0-9_-]{20,}|\b[0-9a-f]{5}-[0-9a-f]{5}\b"
_TOKEN, _SECRET = re.compile(TOKEN), re.compile(SECRET)
_NAME = re.compile(r"[A-Z][A-Z0-9_]{2,63}\Z")
_SIGN_IN_PATH = (r"(login|log-in|log_in|signin|sign-in|sign_in|session|sessions|account_verifications|two-factor|"
                 r"orgs/[^/]+/sso)(/|$)")
_REAUTH = re.compile(r"\breauthorization required\b", re.I)
# A page that lists what the app may do can list something new.
_NEW_SCOPE = re.compile(r"\b(new|additional|more|wants?|would like|requests?|requesting|scopes?|permissions?|access|"
                        r"control|public|private|read|write|repositor(y|ies))\b", re.I)


def clean(text):
    """text with everything that looks like a token or code hidden."""
    return _SECRET.sub("[hidden]", text)


def line(text, cap=FIELD_MAX):
    text = clean(" ".join(str(text).split()))
    return text if len(text) <= cap else text[:cap] + "... (cut)"


def where(url):
    """host/path of url, for a log line or question: no query, no user part, no token-like path part."""
    try:
        u = urllib.parse.urlsplit(url)
    except ValueError:
        return "a malformed address"
    return clean_path("%s%s" % (u.hostname or u.scheme or "?", u.path if u.hostname else ""))


def _address(url):
    """where(url) and the names of its parameters; the values are in the digest only."""
    names = [k for k, _ in urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query, keep_blank_values=True)]
    return where(url) + (" (with %s)" % line(", ".join(names), MAX_TEXT) if names else "")


def clean_path(path):
    """path with token-like parts replaced by a short hash, so two different ones stay different."""
    return _SECRET.sub(lambda m: "[hidden %s]" % hashlib.sha256(m.group().encode()).hexdigest()[:8], path)


def sign_in_page(url):
    u = urllib.parse.urlsplit(url)
    path = u.path.lstrip("/")
    if path.startswith("login/oauth/"):
        return False
    return bool((re.match if u.hostname == "github.com" else re.search)(r"(^|/)" + _SIGN_IN_PATH, path))


def sign_in_text(url, why):
    return ("%s: Devops met %s at %s and closed the lane's browser. Open the lane's profile in your own Chrome, clear "
            "it there yourself, close that Chrome, then answer `done`. Never write a password or code here."
            % (SIGN_IN, why, where(url)))


def seconds(at):
    """A hub time (ISO text; a number in tests) as epoch seconds, or None."""
    if isinstance(at, (int, float)):
        return at
    try:
        t = datetime.datetime.fromisoformat(str(at))
    except ValueError:
        return None
    return (t if t.tzinfo else t.replace(tzinfo=datetime.timezone.utc)).timestamp()


def waiting(job):
    """The newest browser question to the owner, or the helpmee flag set in its place: {id, open, at, ended, question},
    with question None for a flag. None when there is none."""
    ours = (SIGN_IN, CONFIRM)
    asked = [q for q in job.get("questions") or [] if q.get("audience") == "owner"
             and str(q.get("text") or "").startswith(ours)]
    found = [{"id": q["id"], "open": q.get("answer") is None, "at": seconds(q.get("asked_at")) or 0,
              "ended": seconds(q.get("answered_at")) or 0, "question": q}
             for q in asked]
    for f in job.get("flags") or []:  # asking sets a helpmee flag with the question's own text: not a second one
        reason = str(f.get("reason") or "")
        if f.get("kind") == "helpmee" and reason.startswith(ours) and not any(
                q["text"].startswith(reason) for q in asked):
            found.append({"id": f["id"], "open": f.get("cleared_at") is None, "at": seconds(f.get("set_at")) or 0,
                          "ended": seconds(f.get("cleared_at")) or 0, "question": None})
    return max(reversed(found), key=lambda w: w["at"]) if found else None


def body(request):
    """What the request sends, as [name, value] pairs. ValueError when Chrome does not show all of it (a file)."""
    if not request.get("hasPostData"):
        return []
    parts = request.get("postDataEntries") or [{}]
    if not all("bytes" in p for p in parts):
        raise ValueError("Chrome does not show all that %s would send" % where(request["url"]))
    data = b"".join(base64.b64decode(p["bytes"]) for p in parts).decode("utf-8", "surrogateescape")
    kind = next((v for k, v in request["headers"].items() if k.lower() == "content-type"), None) or ""
    if kind.startswith("application/x-www-form-urlencoded"):
        return [list(p) for p in urllib.parse.parse_qsl(data, keep_blank_values=True,
                                                           errors="surrogateescape")]
    mark = kind.partition("boundary=")[2]
    chunks = ("\r\n" + data).split("\r\n--" + mark) if kind.startswith("multipart/form-data") and mark else []
    if len(chunks) > 1 and chunks[0] == "" and chunks[-1].strip() == "--":
        out = []
        for head, _, value in (c.partition("\r\n\r\n") for c in chunks[1:-1]):
            plain = re.fullmatch(r'\s*Content-Disposition: form-data; name="([^"]*)"', head)
            out.append([plain.group(1) if plain else " ".join(head.split()), value])
        return out
    return [["(body)", data]]


def _flat(name, value):
    """A JSON value as [name, value] pairs, one per leaf."""
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    return ([p for k, v in items for p in _flat("%s.%s" % (name, k) if name else str(k), v)]
            or [[name, json.dumps(value, ensure_ascii=False)]])


def _object(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("the request's JSON has one name twice, so it is unclear what it does")
    return dict(pairs)


def _readable(pairs):
    """pairs for the owner: a JSON body by its names. ValueError for one he could not read."""
    if len(pairs) != 1 or pairs[0][0] != "(body)":
        return pairs
    try:
        return _flat("", json.loads(pairs[0][1], object_pairs_hook=_object))
    except RecursionError:
        raise ValueError("the request's JSON is nested too deep to show")
    except json.JSONDecodeError:
        data = pairs[0][1]
        if re.search("passw|secret|code", data, re.I) or clean(data) != data or not "".join(data.split()).isprintable():
            raise ValueError("the request sends something that cannot be shown to the owner" + HIMSELF)
        return pairs


def _secret_name(name):
    """`client_secret`, `clientSecret` and `code` hold a secret; `secret_scanning` and `code_review` are settings."""
    words = [w.lower() for w in _WORD.findall(name)]
    if words[-1:] == ["value"]:
        words.pop()
    return bool(_PASSWORD.search(name) or {"pwd", "pin", "otp", "totp"} & set(words)
                or {"secret", "code", "key", "token"} & set(words[-1:]))


def _name(text):
    return line(text, MAX_TEXT).encode("utf-8", "backslashreplace").decode() or "(no name)"


def _hides(name, value):
    return _secret_name(name) and not _SETTING.fullmatch(value)


def _listed(pairs, show):
    return ["- %s: %r" % (_name(k), "(hidden)" if _hides(k, v) else show(v)) for k, v in pairs]


class Action:
    """One click: the page, the button and the form it belongs to, as the owner will read them."""

    def __init__(self, url, label, form):
        self.url, self.label, self.form = url, label, form
        self.sent = self.refused = False
        self.wanted = self.error = None

    def text(self, request):
        """The question for this request; ValueError when it cannot say what is sent."""
        fields = [[str(k), str(v)] for k, v in self.form["fields"]]
        sent = body(request)
        fresh = dict.fromkeys(re.sub(r"(?<=^required_field_)\w+", "*", k) for k, _ in sent if FRESH.fullmatch(k))
        sent = [p for p in sent if not FRESH.fullmatch(p[0])]
        digest = hashlib.sha256(json.dumps([self.url, request["url"], self.label, self.form["title"],
                                             fields, sent]).encode()).hexdigest()[:12]
        shown = _readable(sent)
        secret = [_name(k) for k, v in shown if _hides(k, v)]
        if secret:
            raise ValueError("the request sends a secret or key (%s) the owner would not see%s"
                             % (", ".join(secret), HIMSELF))
        off = [_name(k) for k, v in fields if v == "off"]
        text = "\n".join([
            "%s: may Devops click %r on %s?" % (CONFIRM, line(self.label), _address(self.url)),
            "Page title: %s" % line(self.form["title"]),
            "It sends: %s %s" % (request["method"], _address(request["url"])),
            *_listed(shown, clean),
            *(["Not compared, new on each page: %s" % ", ".join(fresh)] if fresh else []),
            "The form says:" if fields else "The page has no form values.",
            *_listed([f for f in fields if f[1] != "off"], line),
            *(["Off or not ticked: %s" % ", ".join(off)] if off else []),
            "Form id: %s" % digest,
            "Answer `yes` to allow exactly this once within 24 hours; any other answer means no."])
        if len(text) > MAX_TEXT:
            raise ValueError("the form is too long for one question, so the owner cannot see all of it" + HIMSELF)
        return text

    def known_app(self, request):
        """Authorizing an OAuth app again whose GitHub page says so and names nothing new."""
        page, to = (urllib.parse.urlsplit(u) for u in (self.url, request["url"]))
        text = self.form["text"]
        return (page.hostname == to.hostname == "github.com" and page.path == to.path == "/login/oauth/authorize"
                and self.label.startswith("Authorize ") and bool(_REAUTH.search(text))
                and not _NEW_SCOPE.search(text))


class Gate:
    """Decides each write of a session. `action` is the click under way, if any."""

    def __init__(self, hub, jid, lane, env, used_path, now):
        self.hub, self.jid, self.lane, self.env, self.used_path, self.now = hub, jid, lane, env, used_path, now
        self.action = None

    def __call__(self, request, kind):
        a = self.action
        if a is None or a.sent or kind == "Ping" or urllib.parse.urlsplit(request["url"]).path.startswith("/_private/"):
            return False
        try:
            text = a.text(request)
            a.sent = a.known_app(request) or self._confirmed(a, text)
        except (ValueError, HubError) as e:
            a.error = str(e)
            return False
        if not a.sent and a.wanted is None:
            a.wanted = text
        return a.sent

    def _confirmed(self, action, text):
        job = self.hub.job(self.jid)
        same = [q for q in job.get("questions") or [] if q.get("audience") == "owner"
                and str(q.get("text") or "").strip() == text and q.get("answer") is not None]
        if not same:
            return False
        q = max(reversed(same), key=lambda q: seconds(q.get("asked_at")) or 0)
        at = seconds(q.get("answered_at"))
        if (at is None or not -60 <= self.now() - at <= CONFIRM_MAX
                or not agents.is_owner(q.get("answered_by"), self.lane, self.env)):
            return False
        if str(q["answer"]).strip().strip(".!").lower() not in ("yes", "confirm"):
            action.refused = True
            return False
        return self._use(q["id"])

    def _use(self, qid):
        """Mark the question used; False when it was. Written before the request goes, so a crash cannot reuse it."""
        with os.fdopen(os.open(self.used_path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600), "r+") as f:
            if qid in f.read().split():
                return False
            f.write(qid + "\n")
            f.flush()
            os.fsync(f.fileno())
        return True


def save_token(home, name, tokens):
    """Append the page's one token to the secret store as name. ValueError says why not, never with a token."""
    if not _NAME.match(name):
        raise ValueError("the name must look like NEW_TOKEN (3 to 64 of A-Z, 0-9 and _)")
    if not isinstance(tokens, list) or len(tokens) != 1 or not _TOKEN.fullmatch(str(tokens[0])):
        raise ValueError("the page must show exactly one new GitHub token")
    path = os.path.join(home, ".config", "ops", STORE)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        os.fchmod(fd, 0o600)
        old = f.read()
        if re.search(r"^\s*(export\s+)?%s\s*=" % name, old, re.M):
            raise ValueError("%s exists already; choose another name" % name)
        f.write("%s%s=%s\n" % ("\n" if old and not old.endswith("\n") else "", name, tokens[0]))
