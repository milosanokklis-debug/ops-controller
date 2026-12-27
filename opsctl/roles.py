"""The role table, roles.json: per role the short task it gets and the permission profile it runs with.

A key is a role ("builder": jobs of AI-managed projects) or an agent name ("ops-builder": classic jobs); one name can be
both. modes: which of these jobs start from the entry ([] = none). task: its instructions. model: null = the
job's tier. tools: the built-in tools it has (null = all). allow: the only tools and commands it may use (null = every
one). deny: names of deny groups (agents.DENY_GROUPS) and raw permission rules. What every role is denied, whatever its
entry says, is added by agents.command.
"""
import json
import os
import re

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "roles.json")
MODES = ("managed", "classic")
MODELS = ("opus", "sonnet")
RAW_RULE = re.compile(r"(?:[A-Z]|mcp__).*", re.S)


def _texts(v):
    return isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)


FIELDS = {
    "modes": ("a list of %s" % "|".join(MODES), lambda v: _texts(v) and set(v) <= set(MODES)),
    "task": ("a text", lambda v: isinstance(v, str) and bool(v.strip())),
    "model": ("null or one of %s" % "|".join(MODELS), lambda v: v is None or v in MODELS),
    "tools": ("null or a list with at least one tool", lambda v: v is None or _texts(v) and bool(v)),
    "allow": ("null or a list with at least one rule", lambda v: v is None or _texts(v) and bool(v)),
    "deny": ("a list of groups and rules", _texts),
}


def load(groups, path=PATH):
    """{role: entry}, each deny group replaced by its rules from groups. ValueError names the role and what is wrong."""
    with open(path, encoding="utf-8") as f:
        table = json.load(f)
    for role, entry in table.items():
        for what, names in (("missing", set(FIELDS) - set(entry)), ("unknown", set(entry) - set(FIELDS))):
            if names:
                raise ValueError("role %s: %s field %s" % (role, what, ", ".join(sorted(names))))
        for field, (want, ok) in FIELDS.items():
            if not ok(entry[field]):
                raise ValueError("role %s: %s must be %s, not %r" % (role, field, want, entry[field]))
        rules = []
        for d in entry["deny"]:
            if d not in groups and not RAW_RULE.fullmatch(d):
                raise ValueError("role %s: unknown deny group %r (one of %s)" % (role, d, ", ".join(sorted(groups))))
            rules += groups.get(d, [d])
        entry["deny"] = rules
    return table
