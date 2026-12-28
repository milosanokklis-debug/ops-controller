#!/usr/bin/env python3
"""Write docs/workflow.json, the data of the website's Workflow page (personal-planner).

The flow (step names, arrow labels) is written here. Each role's task, model and permissions are read from the code
and files that enforce them: ROLES, ROLE_CMDS, the deny rules, the agent files, docs/hub/guide.md and, for a role that
starts from it, the role table opsctl/roles.json.

Usage: gen_workflow.py [--check] [--root DIR]
--check writes nothing and exits 1 when the committed file differs from its sources.
"""
import argparse
import ast
import json
import os
import re
import sys
from typing import NamedTuple, Optional

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from opsctl import agents, audit, jobcli, pmcli  # noqa: E402 (needs the path above)

DOC = os.path.join("docs", "workflow.json")
GUIDE = os.path.join("docs", "hub", "guide.md")
TABLE = "opsctl/roles.json"
VERSION = 1  # the website refuses any other: raise it only for a breaking change, after the website reads it
BY_JOB = "Opus or Sonnet, by the job"
OUTSIDERS = ("owner", "system")
NOT_SHOWN = {
    "scribe": "keeps a project's document up to date; no job waits for it",
    "manager": "only in an automatic classic project; the arrows it comes before say so",
    "auditor": "checks the agents on its own schedule, outside a request",
}
# role id -> its name, for a role with an agent file as in the guide's Roles list
TODAY_ROLES = {"qualifier": "Qualifier", "builder": "Builder", "verifier": "Verifier", "qa-kevin": "QA Kevin",
               "taskmaster": "Taskmaster", "pm": "PM", "steven": "BigBossSteven", "devops": "Devops"}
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
    ("settle", "Settle a question or a problem first", "side", "pm"),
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
    ("test", "plan", "The test finds a problem, which becomes a fix job"),
    ("test", "done", "The test passes"),
    ("plan", "owner-question", "A question about the plan"),
    ("owner-question", "plan", "You answer a question about the plan"),
    ("plan", "settle", "A question about the plan of an automatic job without a project"),
    ("build", "settle", "A question, an error or a stopped session in a job without a project"),
    ("ci", "settle", "The checks still fail after a few fixes, in a job without a project"),
    ("settle", "plan", "The PM answers the question about the plan"),
    ("settle", "build", "The PM settles it"),
    ("settle", "question", "The PM leaves the question open"),
    ("settle", "fix", "The PM leaves the problem"),
    ("settle", "owner-help", "The PM needs you to settle it"),
    ("plan", "question", "A question about the plan of an automatic project's job; its manager tries first"),
    ("question", "plan", "The question about the plan is answered"),
    ("build", "question", "A question while building in a project; when it is automatic, its manager tries first"),
    ("question", "build", "The question is answered"),
    ("question", "owner-question", "Only you can decide"),
    ("owner-question", "build", "You answer a question"),
    ("build", "fix",
     "An error the Builder cannot fix, or a stopped session, in a project; when it is automatic, its manager tries first"),
    ("ci", "fix", "The checks fail; in an automatic project its manager tries first"),
    ("fix", "build", "The cause is fixed"),
    ("build", "owner-help", "A step only you can do"),
    ("fix", "owner-help", "A login, money or access only you can give"),
    ("owner-help", "build", "You did your step"),
    ("test", "owner-help", "Something only you can test or set up"),
]

MANAGED_ROLES = {"pm": "PM", "project-planner": "Project planner", "job-planner": "Job planner", "builder": "Builder",
                 "devops": "DevOps", "qa-kevin": "QA Kevin", "taskmaster": "Taskmaster"}
# (id, name, lane, actor, the code that does it as path::name, or None: planned). Still planned: nothing starts the PM on
# a new project, and DevOps, QA Kevin and the Taskmaster have a table entry that no mode opens yet.
MANAGED_STEPS = [
    ("request", "You ask for something and give its goal", "main", "owner", None),
    ("pm", "Take on the project", "main", "pm", None),
    ("plan", "Plan the project", "main", "project-planner", None),
    ("approve", "You approve the plan", "main", "owner", None),
    ("job-plan", "Plan each job", "main", "job-planner", None),
    ("build", "Build it and open a pull request", "main", "builder", "opsctl/agents.py::_table_prompt"),
    ("ci", "Automatic checks", "main", "system", "opsctl/listen/ci_watch.py::_ci_pr"),
    ("qa", "Final review of a risky pull request", "main", "qa-kevin", None),
    ("merge", "Merge", "main", "builder", "opsctl/jobcli.py::_merge_prs"),
    ("test", "Final test", "main", "taskmaster", None),
    ("done", "Done", "main", "system", None),
    ("question", "Answer a question", "side", "pm", "opsctl/pmcli.py::_answer"),
    ("owner-question", "You decide what only you can decide", "side", "owner", "opsctl/pmcli.py::_escalate"),
    ("fix", "Fix what blocks the job", "side", "devops", None),
]
MANAGED_ARROWS = [
    ("request", "pm", "A new request with a goal"),
    ("pm", "plan", "The project needs a plan"),
    ("plan", "approve", "The plan is ready"),
    ("approve", "plan", "You ask for changes"),
    ("approve", "job-plan", "You approve the plan"),
    ("job-plan", "build", "The job's plan is ready"),
    ("build", "ci", "A pull request is open"),
    ("ci", "qa", "The checks pass on a risky pull request"),
    ("ci", "merge", "The checks pass"),
    ("qa", "merge", "The final review passes"),
    ("qa", "build", "The final review fails"),
    ("merge", "test", "The work is merged"),
    ("test", "done", "The test passes"),
    ("build", "question", "A question while building"),
    ("question", "build", "The question is answered"),
    ("question", "owner-question", "Only you can decide"),
    ("owner-question", "question", "You decide"),
    ("build", "fix", "An error the Builder cannot fix"),
    ("ci", "fix", "The checks fail"),
    ("fix", "build", "The cause is fixed"),
]


class Facts(NamedTuple):
    """What the code enforces for a role."""
    commands: Optional[set]  # its `opsctl job` commands, the PM's as "pm <action>"; None: not a role of its own there
    tools: Optional[list]  # None: every tool
    deny: list


class Capability(NamedTuple):
    text: str
    commands: tuple = ()  # one of these lets a role do it; none named: its tools and rules decide
    denied_by: tuple = ()  # one of these deny rules forbids it
    tool: Optional[str] = None  # the tool it needs
    or_tool: Optional[str] = None  # another tool that gets it done: a role with only this one is in neither list
    only_by_command: bool = False  # nothing but these commands does it, so a role without them may not


CAPABILITIES = [
    Capability("Read the code and run its checks", tool="Bash"),
    Capability("Change code", tool="Edit", or_tool="Bash", denied_by=("Bash(git push*)",)),
    Capability("Open a pull request", ("review", "fix-pr"), ("Bash(*gh pr create*)",)),
    Capability("Merge a pull request", ("done", "fix-pr"), ("Bash(*gh pr merge*)",)),
    Capability("Write and store a plan", ("qualify",), only_by_command=True),
    Capability("Approve a plan you follow yourself", only_by_command=True),
    Capability("Approve the plan of an automatic job", ("pm approve",), only_by_command=True),
    Capability("Answer other agents' questions", ("answer", "pm answer"), only_by_command=True),
    Capability("Pass or fail a pull request in the final review", ("qa",), only_by_command=True),
    Capability("Record the result of the final test", ("check-result",), only_by_command=True),
    Capability("Restart a stopped job", ("restart", "pm restart"), only_by_command=True),
    Capability("Create a new repository", ("repo-create", "new-repo create"), ("Bash(*gh repo create*)",)),
    Capability("Ask you for a decision or a step only you can do",
               ("ask owner", "helpmee", "owner-step", "flag set helpmee", "pm escalate"), only_by_command=True),
    Capability("Read the hub's secrets file", denied_by=("Read(~/.config/ops/**)",)),
]


def _lacks(facts, tool):
    return tool is not None and (tool in facts.deny or (facts.tools is not None and tool not in facts.tools))


def permissions(facts):
    """(may, may_not) texts. What no command, tool or rule settles is in neither list."""
    may, may_not = [], []
    for c in CAPABILITIES:
        no_tool = _lacks(facts, c.tool)
        denied = (no_tool and _lacks(facts, c.or_tool or c.tool)) or any(rule in facts.deny for rule in c.denied_by)
        by_command = c.commands or c.only_by_command
        if (facts.commands or set()) & set(c.commands) or not (by_command or denied or no_tool):
            may.append(c.text)
        elif by_command and facts.commands is None:
            continue
        elif denied or c.only_by_command:
            may_not.append(c.text)
    return may, may_not


def _read(root, path):
    with open(os.path.join(root, path), encoding="utf-8") as f:
        return f.read()


def _field(root, path, key):
    """A field of an agent file's frontmatter, or None."""
    return audit._head(root, path).get(key, "").strip() or None


def _tools(root, path):
    line = _field(root, path, "tools")
    return line and re.findall(r"[^,\s(]+(?:\([^)]*\))?", line)


def _agent_file(role):
    name = agents.ROLES[role][0]
    return os.path.join("agents", "%s.md" % {"ops-builder": "builder"}.get(name, name))


def _commands(role):
    """The role's commands (Facts.commands), None without any; "ask owner" when its questions go to the owner."""
    if role == "pm":
        return {"pm " + action for action in pmcli.ACTIONS}
    commands = jobcli.ROLE_CMDS.get(role)
    return commands and commands | ({"ask owner"} if jobcli.ASK_AUDIENCE.get(role) == "owner" else set())


def _classic_entry(role):
    """The role table entry that starts the role for a new classic job, None for its agent file."""
    return agents.table_entry(role, {}, table=bool(agents.opens(agents.agent_name(role, {}), "classic")))


def _entry_facts(role, entry):
    tools = [rule.split("(")[0] for rule in entry["allow"]] if entry["allow"] else entry["tools"]
    return Facts(_commands(role), tools, agents.table_deny(entry))


def classic_facts(root, role):
    """What today's launch of the role enforces: its commands, tools and deny rules."""
    entry = _classic_entry(role)
    if entry:
        return _entry_facts(role, entry)
    argv = agents.command(role, {}, HERE, session_id="00000000-0000-0000-0000-000000000000").argv
    return Facts(_commands(role), _tools(root, _agent_file(role)), argv[argv.index("--disallowedTools") + 1:])


def _guide_task(root, name):
    """The role's line in the guide's Roles list, as a sentence of its own."""
    section = _read(root, GUIDE).split("\n## Roles\n", 1)[1].split("\n## ", 1)[0]
    m = re.search(r"^- %s: (.+)$" % re.escape(name), section, re.M)
    if not m:
        raise ValueError("%s: no line for %s under Roles" % (GUIDE, name))
    text = m.group(1).replace("`", "")
    return text[0].upper() + text[1:]


def _model(model):
    return model.capitalize() if model else BY_JOB


def _role(role, name, facts, task, model, status, source):
    may, may_not = permissions(facts) if facts else ([], [])
    return {"id": role, "name": name, "task": task, "may": may, "may_not": may_not, "model": model, "status": status,
            "source": source}


def _plain_task(text):
    """The sentences of a role table task's first paragraph that name no command."""
    return " ".join(x for x in re.split(r"(?<=[.!?])\s+", text.split("\n\n", 1)[0]) if "`" not in x)


def _table_role(role, name, entry, status):
    return _role(role, name, _entry_facts(role, entry), _plain_task(entry["task"]), _model(entry["model"]), status, TABLE)


def today_roles(root):
    out = []
    for role, name in TODAY_ROLES.items():
        entry = role != "verifier" and _classic_entry(role)
        if entry:
            out.append(_table_role(role, name, entry, "built"))
            continue
        if role == "verifier":  # a subagent in the Builder's session: the Builder's deny rules, no commands of its own
            source = VERIFIER
            facts = Facts(None, _tools(root, source), classic_facts(root, "builder").deny)
            model = _field(root, source, "model")
        else:
            source, facts, model = _agent_file(role), classic_facts(root, role), agents.ROLES[role][1]
        out.append(_role(role, name, facts, _guide_task(root, name), _model(model), "built", source))
    return out


def managed_roles():
    """The roles of an AI-managed project, from the role table (opsctl/roles.json): a role without an entry there is
    planned and has no details yet; one with an entry is built once managed jobs start from it."""
    unknown = {key for key in agents.TABLE if agents.opens(key, "managed")} - set(MANAGED_ROLES)
    if unknown:
        raise ValueError("opsctl/roles.json has roles the managed flow does not show: %s. Add them to MANAGED_ROLES "
                         "and give each a step" % ", ".join(sorted(unknown)))
    out = []
    for role, name in MANAGED_ROLES.items():
        entry = agents.TABLE.get(role)
        if entry:
            out.append(_table_role(role, name, entry, "built" if agents.opens(role, "managed") else "planned"))
        else:
            out.append(_role(role, name, None, None, None, "planned", TABLE))
    return out


def _status(root, step, code):
    """built when `code` (path::name) exists, planned when None; ValueError for a name that is not there."""
    if code is None:
        return "planned"
    path, name = code.split("::")
    try:
        tree = ast.parse(_read(root, path))
    except FileNotFoundError:
        raise ValueError("managed step %s: no file %s" % (step, path))
    if not any(isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name == name for n in ast.walk(tree)):
        raise ValueError("managed step %s: %s is not in %s" % (step, name, path))
    return "built"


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
        _view("today", [s + ("built",) for s in TODAY_STEPS], TODAY_ARROWS, today_roles(root)),
        _view("managed", [s[:4] + (_status(root, s[0], s[4]),) for s in MANAGED_STEPS], MANAGED_ARROWS,
              managed_roles())]}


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
