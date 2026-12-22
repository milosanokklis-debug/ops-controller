"""`opsctl job followup`: a finding nobody fixes now, filed on GitHub so another agent can fix it later.

One finding is one issue with the label LABEL and a hidden marker line that holds its fingerprint. Duplicates are
found by listing the labelled issues and comparing markers. A security finding on a repo that is not private becomes a
draft security advisory and never an issue. clean() takes private data out before anything is sent.
"""
import ipaddress
import json
import re
import textwrap

from opsctl.proof import EXCERPT_ITEM_MAX

LABEL = "agent-finding"
KINDS = ("security", "bug", "refactor", "test", "docs", "cost", "other")
FINGERPRINT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/#@+-]{0,199}")
TITLE_MAX = 200


class NotFiled(Exception):
    """GitHub did not take the finding; the text says why."""


def marker(fingerprint):
    return "<!-- agent-finding:%s -->" % fingerprint


_CUT = "[redacted]"
_ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_PASSWORD = r"""(?:password|passwd|pwd|passphrase|passcode|(?<![a-z0-9])pw(?![a-z]))\w{0,99}(?!\w)
    | (?!(?-i:(?<![\w-])PASS\s*:\s)) (?<!by)(?<!com)(?<!sur) pass(?![a-z])\w{0,99}(?!\w)"""
_NAME = _PASSWORD + r""" | (?:key|token|secret|credential|sessionid)\w{0,99}(?!\w)
    | _auth(?!\w) | (?<=")auth(?=")"""
_IS = r"""(?:\\?["']\]?)?\s{0,99}(?::\s{0,99}[\w.\[\]|]{1,99}(?=\s{0,99}=[^=]))?\s{0,99}(?:=>|\?=|[:=]+)\s{0,99}"""
_VALUE = r"""(?:[bfru]{1,2}(?=["']))?(?:\\"[^"]*"|\\'[^']*'|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|["'][^\n]*|[^\s"']+)"""
_SECRETS = re.compile(r"""(?imx) gh[pousr]_[a-z0-9]{16,} | github_pat_\w{16,} | glpat-[\w-]{16,} | npm_[a-z0-9]{30,}
    | \b(?:hf_|dop_v1_|shp(?:at|ca|pa|ss)_|pypi-)[\w-]{30,}
    | (?:AKIA|ASIA)[0-9A-Z]{16} | xox[a-z]-[\w-]+ | AIza[\w-]{30,} | \bya29\.[\w-]+
    | \bSG\.[\w-]{16,}\.[\w-]{16,} | AGE-SECRET-KEY-1\w+ | eyJ[\w-]+\.[\w-]+\.[\w-]*
    | \A[\s\S]*-----END\ [A-Z\ ]*PRIVATE\ KEY-----
    | (?<![\w+/])(?-i:(?=\S{0,59}[A-Z])(?=\S{0,59}[a-z]))(?=[a-z0-9+/]*?[a-z0-9+]{24}|(?:[a-z+/]*\d){4})[a-z0-9+/]{60,}=*
      (?:\r?\n[ \t]*(?:(?:[\w./-]+:)?\d+[:\t-][ \t]*)?[a-z0-9+/]+=*(?=\s|\Z))*
    | (?:%(name)s) %(is)s (?:[|>][+-]?\d?|\() [ \t]*(?:(?:\r?\n[ \t]*)+(?<=[ \t])[^\n]+)+
    | (?:(?:key|token|secret)\w{0,99})? (?:%(password)s) %(is)s [^\s"'][^\n]*
    | (?:%(name)s) %(is)s [^\s"'(\[{]{0,200}(?:[(\[{][^\n"']{0,200}|\s*(?:\|\||\?\?|\bor\b)\s*)["'][^\n]*
    | (?:%(name)s) %(is)s %(value)s (?:\s*(?:,\s*)?["']?value %(is)s %(value)s)?
    | (?:%(name)s) (?:["']\s*(?:,\s*)?|\s+)["']?value %(is)s %(value)s
    | (?-i:[A-Z_]_SECRET=)[^\s"'][^\n]* | \bENV\s+\w*?(?:%(name)s)\s+\S[^\n]*
    | (?:%(password)s)(?:\s*\(\s*|\s+)(?:"[^"\n]+"|'[^'\n]+') | \bdefine\(\s*["']\w*?(?:%(password)s)["']\s*,\s*%(value)s
    | (?:%(name)s) [^\n]{0,99}? ["'](?=[^"'\s]*\d)[^"'\s]{8,}["']
    | \w_(?:%(name)s)\s+\S{16,}
    | (?<![\w-])--[\w-]{0,99}(?:%(name)s)[\w-]{0,99}\s+(?!\s|(?:=>|\?=|[:=]+)\s)\S+
    | <(?:[\w:.-]+\s+(?:name|key)=["'])?[\w:.-]*(?:%(name)s)["']?(?:\s[^<>\n]*)?>(?:<!\[CDATA\[)?[^<\n]+(?=</|]]>)
    | (?<![\w-])(?:-u\s*|--(?:proxy-)?user[\s=]+)[^\s:]+:\S+
    | \b(?:sshpass|mysql\w*|mariadb\w*|mongo\w*|docker\s+login)\b[^\n]{0,200}?\s-p\s*\S+
    | \bredis-cli\b[^\n]{0,200}?\s-a\s*\S+ | \brequirepass\s+\S+
    | \blogin\s+\S+\s+password\s+\S+ | \bidentified\s+by\s+%(value)s
    | [rs]k_(?:live|test)_\w+ | whsec_\w+ | [?&](?:x-amz-[\w-]+|sig|signature)=[^\s&]+
    | (?:hooks\.slack\.com|discord(?:app)?\.com/api/webhooks|api\.telegram\.org)/\S+
    | (?:authorization|cookie)["']?\]?\s*[:=](?=\s*(?:["']|(?:basic|bearer|digest|token)\s)|[^\n]{0,500}(?:[\d=]|\S{16}))[^\n]+
    | (?<=://)[^/\s]+@""" % {"name": _NAME, "password": _PASSWORD, "is": _IS, "value": _VALUE})
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_IPV4 = re.compile(r"(?<![\w.])\d{1,3}(?:\.\d{1,3}){3}(?!\d|\.\d)")
_IPV6 = re.compile(r"(?<!\w)[0-9A-Fa-f:]{0,39}:[0-9A-Fa-f:]{0,39}[0-9A-Fa-f](?!\w)")
_LOCAL_NAME = re.compile(r"(?i)(?<![\w.-])[\w-]+(?:\.[\w-]+)*\.(?:ts\.net|local)(?![\w(-]|\.\w)")
_HOME = re.compile(r"""(?<![\w.-])(?:/var)?/(?:home|Users)/[^\s/"'`:;,)]+|(?<!\w)-(?:home|Users)-[^\s/-]+(?=-)|(?<![\w.-])/root(?![\w-])"""
                   r"""|[A-Za-z]:\\+Users\\+(?:[^\\\n"']+(?=\\)|[^\\\s]+)""")


def _ipv6(m):
    try:
        ipaddress.IPv6Address(m.group(0))
    except ValueError:
        return m.group(0)
    return "[ip]"


def _clean_text(text, redact, hosts, home):
    text = redact(_SECRETS.sub(_CUT, _ANSI.sub("", text)))
    text = _IPV6.sub(_ipv6, _IPV4.sub("[ip]", _EMAIL.sub("[email]", text)))
    for host in hosts:
        text = re.sub(r"(?i)(?<![a-z0-9])%s(?:\.[\w-]+)*(?![a-z0-9])" % re.escape(host), "[host]", text)
    text = _LOCAL_NAME.sub("[host]", text)
    if len(home) > 1:
        text = re.sub(re.escape(home) + r"(?![\w-])", "~", text)
    return _HOME.sub("~", text).replace("<!--", "<! --")


def clean(f, redact, hosts, home):
    """(f, changed): f without tokens and secrets, email and IP addresses, home folders, local names and hosts; nobody
    is @mentioned and the title is one line of at most TITLE_MAX. changed names the fields that held any of these.
    Raises ValueError when the fingerprint does."""
    def text(v):
        return _clean_text(v, redact, hosts, home)

    def without_half_a_secret(i):
        cut = len(i.get("excerpt", "")) == EXCERPT_ITEM_MAX
        return dict(i, excerpt=i["excerpt"].partition("\n")[2] or _CUT) if cut else i

    if text(f["fingerprint"]) != f["fingerprint"]:
        raise ValueError("the fingerprint holds a secret, an address or a host name; choose another one")
    out = {k: text(v) for k, v in f.items() if k != "proof"}
    out["proof"] = [{k: text(v) if isinstance(v, str) else v for k, v in without_half_a_secret(i).items()}
                    for i in f["proof"]]
    changed = [k for k in out if out[k] != f[k]]
    for k in ("title", "problem", "fix"):
        out[k] = re.sub(r"@(?=\w)", "@\u200b", out[k])
    out["title"] = " ".join(out["title"].split())[:TITLE_MAX]
    return out, changed


def _item(i):
    if i["kind"] == "metric":
        return "%s: %s%s" % (i["name"], i["before"], " -> %s" % i["after"] if "after" in i else "")
    head = "$ %s\n(exit %d)" % (i["command"], i["exit"]) if i["kind"] == "cmd" else i.get("ref") or i["url"]
    return "\n".join([head] + ([i["excerpt"]] if i.get("excerpt") else []))


def body(f, source):
    """The issue or advisory text of finding f; proof is indented, so nothing in it renders."""
    proof = "\n\n".join(textwrap.indent(_item(i), "    ") for i in f["proof"])
    return "\n".join([
        marker(f["fingerprint"]), "**Where:** `%s`" % f["at"], "**Kind:** %s" % f["kind"], "",
        "## What goes wrong, and when", f["problem"], "", "## Proof", "", proof, "",
        "## Suggested fix", f["fix"], "", "## Source", source,
        "A PR that fixes this issue says `Closes #<its number>`."])


def _call(gh, what, *argv):
    rc, text = gh(["api", *argv])
    if rc != 0:
        raise NotFiled("%s: %s" % (what, " ".join(text.split())[:300]))
    return text


def _json(text, what):
    try:
        return json.loads(text)
    except ValueError:
        raise NotFiled("%s: gh gave no JSON" % what)


def _listed(gh, path):
    what = "the duplicate check failed"
    lines = _call(gh, what, "--paginate", path, "--jq", ".[]").splitlines()
    return [_json(line, what) for line in lines if line.strip()]


def _has_marker(text, fingerprint):
    return marker(fingerprint) in (line.rstrip() for line in (text or "").splitlines())


def _create(gh, path, fields):
    argv = [a for k, v in fields for a in ("-f", "%s=%s" % (k, v))]
    made = _json(_call(gh, "GitHub refused it", "-X", "POST", path, *argv), "GitHub's answer")
    return made["html_url"]


def _issue(gh, repo, info, f, text):
    if not info.get("has_issues"):
        raise NotFiled("issues are off in %s" % repo)
    if not (info.get("permissions") or {}).get("push"):
        raise NotFiled("no right to label issues in %s" % repo)
    listed = _listed(gh, "repos/%s/issues?labels=%s&state=all&per_page=100" % (repo, LABEL))
    for i in listed:
        if (i["state"] == "open" or i.get("state_reason") == "not_planned") and _has_marker(i.get("body"), f["fingerprint"]):
            return i["html_url"], False
    if not listed:
        try:
            _call(gh, "the label could not be made", "-X", "POST", "repos/%s/labels" % repo, "-f", "name=" + LABEL,
                  "-f", "color=5319e7", "-f", "description=Found by an agent and not fixed yet")
        except NotFiled as e:
            if "already_exists" not in str(e):
                raise
    fields = [("title", f["title"]), ("body", text), ("labels[]", LABEL)]
    return _create(gh, "repos/%s/issues" % repo, fields), True


def _advisory(gh, repo, f, text):
    for a in _listed(gh, "repos/%s/security-advisories?per_page=100" % repo):
        if a["state"] in ("draft", "triage") and _has_marker(a.get("description"), f["fingerprint"]):
            return a["html_url"], False
    fields = [("summary", f["title"]), ("severity", "medium"), ("vulnerabilities[][package][ecosystem]", "other"),
              ("description", text + "\nThe severity is a placeholder: nobody rated it yet.")]
    return _create(gh, "repos/%s/security-advisories" % repo, fields), True


def publish(gh, repo, f, text):
    """(url, made, private) of the clean finding f, text its body(): made is False when GitHub already had it, private
    True for an advisory. Raises NotFiled."""
    what = "%s could not be read" % repo
    info = _json(_call(gh, what, "repos/" + repo), what)
    if info.get("visibility") not in ("public", "internal", "private"):
        raise NotFiled("the visibility of %s is unknown" % repo)
    private = f["kind"] == "security" and info["visibility"] != "private"
    return (*(_advisory(gh, repo, f, text) if private else _issue(gh, repo, info, f, text)), private)
