#!/usr/bin/env python3
"""Write docs/workflow.json, the data of the website's Workflow page (personal-planner).

The flow (step names, arrow labels) is written here. Each role's task, model and permissions are read from the code
and files that enforce them: ROLES, ROLE_CMDS, the deny rules, the agent files and docs/hub/guide.md.

Usage: gen_workflow.py [--check] [--root DIR]
--check writes nothing and exits 1 when the committed file differs from its sources.
"""
import argparse
import json
import os
import re
import sys
from typing import NamedTuple, Optional

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from opsctl import agents, jobcli  # noqa: E402 (needs the path above)

DOC = os.path.join("docs", "workflow.json")
GUIDE = os.path.join("docs", "hub", "guide.md")
VERSION = 1  # the website refuses any other: raise it only for a breaking change, after the website reads it
BY_JOB = "Opus or Sonnet, by the job"
OUTSIDERS = ("owner", "system")
NOT_SHOWN = {
    "scribe": "keeps a project's document up to date; no job waits for it",
    "manager": "watches a whole project, not one request on its way to done",
    "auditor": "checks the agents on its own schedule, outside a request",
}
# role id -> its name in the guide's Roles list
TODAY_ROLES = {"qualifier": "Qualifier", "builder": "Builder", "verifier": "Verifier", "qa-kevin": "QA Kevin",
               "taskmaster": "Taskmaster", "steven": "BigBossSteven", "devops": "Devops"}
VERIFIER = os.path.join("plugins", "kit-code", "agents", "verifier.md")

# (id, name, lane, actor)
TODAY_STEPS = [
    ("request", "You ask for something", "main", "owner"),
    ("plan", "Read the code and write the plan", "main", "qualifier"),
    ("approve", "You approve the plan", "main", "owner"),
    ("build", "Build it and open a pull request", "main", "builder"),
    ("ci", "Automatic checks", "main", "system"),
    ("review", "Independent review of a critical job", "main", "verifier"),
    ("qa", "Final review, when the job needs one", "main", "qa-kevin"),
    ("merge", "Merge", "main", "builder"),
    ("test", "Final test on the running version", "main", "taskmaster"),
    ("done", "Done", "main", "system"),
    ("question", "Answer a question", "side", "steven"),
    ("owner-question", "You answer a question", "side", "owner"),
    ("fix", "Fix what blocks the job", "side", "devops"),
    ("owner-help", "You do what only you can do", "side", "owner"),
]
# (from, to, label)
TODAY_ARROWS = [
    ("request", "plan", "A new request"),
    ("plan", "approve", "The plan is ready"),
    ("approve", "plan", "You ask for changes"),
    ("approve", "build", "You approve the plan"),
    ("build", "ci", "A pull request is open"),
    ("ci", "review", "The checks pass on a critical job"),
    ("ci", "qa", "The checks pass and a final review is needed"),
    ("ci", "merge", "The checks pass and no review is needed"),
    ("review", "qa", "The review passes and a final review is needed"),
    ("review", "merge", "The review passes"),
    ("review", "build", "The review finds a problem"),
    ("qa", "merge", "The final review passes"),
    ("qa", "build", "The final review fails"),
    ("merge", "test", "The work is merged"),
    ("test", "build", "The test finds a problem, which becomes a fix job"),
    ("test", "done", "The test passes"),
    ("plan", "owner-question", "A question about the plan"),
    ("owner-question", "plan", "You answer a question about the plan"),
    ("plan", "question", "A question about the plan of an automatic job"),
    ("question", "plan", "The question about the plan is answered"),
    ("build", "question", "A question while building"),
    ("question", "build", "The question is answered"),
    ("question", "owner-question", "Only you can decide"),
    ("owner-question", "build", "You answer a question"),
    ("build", "fix", "An error the Builder cannot fix, or a stopped session"),
    ("ci", "fix", "The checks fail"),
    ("fix", "build", "The cause is fixed"),
    ("build", "owner-help", "A step only you can do"),
    ("fix", "owner-help", "A login, money or access only you can give"),
    ("owner-help", "build", "You did your step"),
    ("test", "owner-help", "Something only you can test or set up"),
]


class Facts(NamedTuple):
    """What the code enforces for a role."""
    commands: Optional[set]  # its `opsctl job` commands; None: not a role of its own there
    tools: Optional[list]  # None: every tool
    deny: list


class Capability(NamedTuple):
    may: str
    may_not: str
    commands: tuple = ()  # one of these lets a role do it
    denied_by: tuple = ()  # one of these deny rules forbids it
    tool: Optional[str] = None  # the tool it needs
    only_by_command: bool = False  # nothing but these commands does it, so a role without them may not
    open_unless_denied: bool = False


CAPABILITIES = [
    Capability("Change code", "Change code", tool="Edit", denied_by=("Edit", "Bash(git push*)"),
               open_unless_denied=True),
    Capability("Open a pull request", "Open a pull request", ("review", "fix-pr"), ("Bash(*gh pr create*)",)),
    Capability("Merge a pull request once its checks pass", "Merge a pull request", ("done", "fix-pr"),
               ("Bash(*gh pr merge*)",)),
    Capability("Write and store a plan", "Write and store a plan", ("qualify",), only_by_command=True),
    Capability("Approve a plan", "Approve a plan", only_by_command=True),
    Capability("Answer other agents' questions", "Answer other agents' questions", ("answer",), only_by_command=True),
    Capability("Pass or fail a pull request in the final review", "Pass or fail a pull request in the final review",
               ("qa",), only_by_command=True),
    Capability("Record the result of the final test", "Record the result of the final test", ("check-result",),
               only_by_command=True),
    Capability("Restart a stopped job", "Restart a stopped job", ("restart",), only_by_command=True),
    Capability("Create a new repository", "Create a new repository", ("repo-create", "new-repo create"),
               ("Bash(*gh repo create*)",)),
    Capability("Ask you to do a step only you can do", "Ask you to do a step only you can do",
               ("helpmee", "owner-step", "flag set helpmee"), only_by_command=True),
    Capability("Read the hub's secrets file", "Read the hub's secrets file", denied_by=("Read(~/.config/ops/**)",),
               open_unless_denied=True),
]
SECRETS = CAPABILITIES[-1][:2]


def permissions(facts):
    """(may, may_not) texts. What no command, tool or rule settles is in neither list."""
    may, may_not = [], []
    for c in CAPABILITIES:
        no_tool = c.tool and facts.tools is not None and c.tool not in facts.tools
        denied = no_tool or any(rule in facts.deny for rule in c.denied_by)
        if (facts.commands and facts.commands & set(c.commands)) or (c.open_unless_denied and not denied):
            may.append(c.may)
        elif denied or (c.only_by_command and facts.commands is not None):
            may_not.append(c.may_not)
    return may, may_not


def _read(root, path):
    with open(os.path.join(root, path), encoding="utf-8") as f:
        return f.read()


def _field(root, path, key):
    """A field of an agent file's frontmatter, or None."""
    m = re.search(r"^%s:(.*)$" % key, _read(root, path).split("\n---\n", 1)[0], re.M)
    return m and m.group(1).strip()


def _tools(root, path):
    line = _field(root, path, "tools")
    return line and re.findall(r"[^,\s(]+(?:\([^)]*\))?", line)


def _agent_file(role):
    return os.path.join("agents", os.path.basename(_definition(role)))


def _definition(role):
    name = agents.ROLES[role][0]
    return "%s.md" % {"ops-builder": "builder"}.get(name, name)


def _denied(argv):
    return argv[argv.index("--disallowedTools") + 1:]


def classic_facts(root, role):
    """What today's launch of the role enforces: its commands, its agent file's tools line and its deny rules."""
    argv = agents.command(role, {}, HERE, session_id="00000000-0000-0000-0000-000000000000").argv
    return Facts(jobcli.ROLE_CMDS[role], _tools(root, _agent_file(role)), _denied(argv))


def _guide_task(root, name):
    """The role's line in the guide's Roles list, as a sentence of its own."""
    section = _read(root, GUIDE).split("\n## Roles\n", 1)[1].split("\n## ", 1)[0]
    m = re.search(r"^- %s: (.+)$" % re.escape(name), section, re.M)
    if not m:
        raise ValueError("%s: no line for %s under Roles" % (GUIDE, name))
    text = m.group(1).replace("`", "")
    return text[0].upper() + text[1:]


def _role(role, name, facts, task, model, status, source):
    may, may_not = permissions(facts) if facts else ([], [])
    return {"id": role, "name": name, "task": task, "may": may, "may_not": may_not, "model": model, "status": status,
            "source": source}


def today_roles(root):
    out = []
    for role, name in TODAY_ROLES.items():
        if role == "verifier":  # a subagent in the Builder's session: the Builder's deny rules, no commands of its own
            source = VERIFIER
            facts = Facts(None, _tools(root, source), classic_facts(root, "builder").deny)
            model = _field(root, source, "model")
        else:
            source, facts, model = _agent_file(role), classic_facts(root, role), agents.ROLES[role][1]
        out.append(_role(role, name, facts, _guide_task(root, name), model.capitalize() if model else BY_JOB, "built",
                         source))
    return out


def _view(name, steps, arrows, roles):
    """One view, its links checked. steps: (id, name, lane, actor, status)."""
    actor = {s[0]: s[3] for s in steps}
    known = set(OUTSIDERS) | {r["id"] for r in roles}
    for step, who in actor.items():
        if who not in known:
            raise ValueError("%s view: step %s has an unknown actor %s" % (name, step, who))
    for a, b, label in arrows:
        for end in (a, b):
            if end not in actor:
                raise ValueError("%s view: arrow %r points at a missing step %s" % (name, label, end))
    for r in roles:
        r["started_by"] = list(dict.fromkeys(
            label for a, b, label in arrows if actor[b] == r["id"] and actor[a] != r["id"]))
    return {"id": name, "steps": [dict(zip(("id", "name", "lane", "actor", "status"), s)) for s in steps],
            "arrows": [{"from": a, "to": b, "label": label} for a, b, label in arrows], "roles": roles}


def build(root):
    return {"version": VERSION, "views": [
        _view("today", [s + ("built",) for s in TODAY_STEPS], TODAY_ARROWS, today_roles(root))]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--root", default=HERE)
    args = ap.parse_args(argv)
    path = os.path.join(args.root, DOC)
    text = json.dumps(build(args.root), indent=1, ensure_ascii=False) + "\n"
    if not args.check:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return 0
    try:
        same = _read(args.root, DOC) == text
    except FileNotFoundError:
        same = False
    if not same:
        print("%s is out of date: a role's model, commands, permissions or guide line changed. "
              "Run python3 scripts/gen_workflow.py and commit the file." % DOC, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
