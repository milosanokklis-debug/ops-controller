"""`opsctl job followup`: a finding nobody fixes now, filed on GitHub so another agent can fix it later.

One finding is one issue with the label LABEL and a hidden marker line that holds its fingerprint. Duplicates are
found by listing the labelled issues and comparing markers.
"""
import json
import re
import textwrap

LABEL = "agent-finding"
KINDS = ("security", "bug", "refactor", "test", "docs", "cost", "other")
FINGERPRINT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/#@+-]{0,199}")
TITLE_MAX = 200


class NotFiled(Exception):
    """GitHub did not take the finding; the text says why."""


def marker(fingerprint):
    return "<!-- agent-finding:%s -->" % fingerprint


def _clean_text(text):
    return text.replace("<!--", "<! --")


def clean(f):
    """f with every text safe to publish; the title is one line of at most TITLE_MAX."""
    out = {k: _clean_text(v) for k, v in f.items() if k != "proof"}
    out["title"] = " ".join(out["title"].split())[:TITLE_MAX]
    out["proof"] = [{k: _clean_text(v) if isinstance(v, str) else v for k, v in i.items()} for i in f["proof"]]
    return out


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
        "A PR that fixes this says `Closes #<this issue's number>`."])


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


def _has_marker(item, fingerprint):
    text = item.get("body") or ""
    return marker(fingerprint) in (line.rstrip() for line in text.splitlines())


def _create(gh, path, fields):
    argv = [a for k, v in fields for a in ("-f", "%s=%s" % (k, v))]
    made = _json(_call(gh, "GitHub refused it", "-X", "POST", path, *argv), "GitHub's answer")
    return made["html_url"]


def _issue(gh, repo, f, text):
    listed = _listed(gh, "repos/%s/issues?labels=%s&state=all&per_page=100" % (repo, LABEL))
    for i in listed:
        if (i["state"] == "open" or i.get("state_reason") == "not_planned") and _has_marker(i, f["fingerprint"]):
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


def publish(gh, repo, f, source):
    """(url, made): f's issue on repo, or the one that already holds its marker (made False). Raises NotFiled."""
    return _issue(gh, repo, f, body(f, source))
