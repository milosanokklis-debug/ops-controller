"""agent-improver's PreToolUse hook: WebFetch only on the allowlisted URL prefixes, WebSearch only with
allowed_domains inside SEARCH_DOMAINS. Reads the hook's JSON on stdin; exit 2 (stderr = the reason) blocks the call,
exit 0 lets it run. It fails closed: anything it cannot read is blocked. Standalone (run with `python3 -I`), so it
imports nothing from opsctl. https://code.claude.com/docs/en/hooks
"""
import json
import sys
from urllib.parse import urlsplit

# ECC only from its official owner path (the project warns that copies may carry malware); affaan-m/ECC is its
# current name, everything-claude-code the old one GitHub redirects.
REPOS = ("affaan-m/everything-claude-code", "affaan-m/ECC", "wshobson/agents", "VoltAgent/awesome-claude-code-subagents",
         "anthropics")
SITES = ("docs.anthropic.com", "docs.claude.com", "code.claude.com", "www.anthropic.com")
PREFIXES = (tuple("https://%s/" % s for s in SITES)
            + tuple(p % r for r in REPOS for p in ("https://github.com/%s/", "https://raw.githubusercontent.com/%s/",
                                                   "https://api.github.com/repos/%s/")))
SEARCH_DOMAINS = SITES + ("github.com",)


def url_allowed(url):
    if not isinstance(url, str):
        return False
    try:
        u = urlsplit(url.strip())
        port = u.port
    except ValueError:
        return False
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https") or port is not None or u.netloc.lower() != host:
        return False
    path = u.path.lower()
    if "%" in path or "\\" in path or any(seg in (".", "..") for seg in path.split("/")):
        return False
    here = "https://%s%s/" % (host, path.rstrip("/"))
    return any(here.startswith(p.lower()) for p in PREFIXES)


def search_allowed(domains):
    return (isinstance(domains, list) and bool(domains)
            and all(isinstance(d, str) and d.lower() in SEARCH_DOMAINS for d in domains))


def reason(payload):
    """None when the call may run, else why it is blocked."""
    tool, inp = payload.get("tool_name"), payload.get("tool_input") or {}
    if tool == "WebFetch" and not url_allowed(inp.get("url")):
        return "WebFetch blocked: %r is not on agent-improver's allowlist (%s)" % (inp.get("url"), ", ".join(PREFIXES))
    if tool == "WebSearch" and not search_allowed(inp.get("allowed_domains")):
        return "WebSearch blocked: pass allowed_domains, each one of: %s" % ", ".join(SEARCH_DOMAINS)
    return None


def main():
    try:
        why = reason(json.load(sys.stdin))
    except Exception as e:
        why = "web guard could not read the call: %s" % e
    if why:
        sys.stderr.write(why + "\n")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
