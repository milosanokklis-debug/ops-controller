"""docs/hub/guide.md names only commands, job states and flag kinds that exist."""
import argparse
import os
import re
import unittest

from opsctl import hub, jobcli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIFE = ("draft", "qualifying", "needs_answers", "awaiting_approval", "approved", "building", "review", "done")


def subcommands(parser):
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            return a.choices
    return {}


def rows(text, heading):
    """The backticked first cells of the table under `## heading`."""
    part = text.split("\n## %s\n" % heading, 1)
    body = part[1].split("\n## ", 1)[0] if len(part) == 2 else ""
    return re.findall(r"^\| `([^`]+)` \|", body, re.M)


def unknown(text):
    """Every `opsctl job` command, state and flag kind the text names that does not exist."""
    jobs = subcommands(jobcli.parser())
    bad = []
    for name, op in re.findall(r"opsctl job ([a-z][a-z-]*)(?: ([a-z]+))?", text):
        ops = {"proof": subcommands(jobs["proof"]), "flag": ("set", "clear")}.get(name)
        if name not in jobs:
            bad.append("command " + name)
        elif ops and op and op not in ops:
            bad.append("command %s %s" % (name, op))
    states = text.split("\n## Job states\n", 1)[-1].split("\n## ", 1)[0]
    cells = [s for line in states.splitlines() if line.startswith("|") for s in re.findall(r"`([a-z_]+)`", line)]
    bad += ["state " + s for s in cells if s not in hub.JOB_STATES + ("auto", "plan")]
    bad += ["flag " + f for f in re.findall(r"flag (?:set|clear) --kind ([a-z_]+)", text) if f not in hub.FLAGS]
    bad += ["flag " + f for f in rows(text, "Flags") if f not in hub.FLAGS]
    return bad


class HubGuideTest(unittest.TestCase):
    def guide(self):
        with open(os.path.join(ROOT, "docs", "hub", "guide.md"), encoding="utf-8") as f:
            return f.read()

    def test_names_exist_and_life_and_flags_are_covered(self):
        text = self.guide()
        self.assertEqual(unknown(text), [])
        self.assertEqual([s for s in LIFE if s not in rows(text, "Job states")], [])
        self.assertEqual(sorted(rows(text, "Flags")), sorted(hub.FLAGS))
        self.assertLessEqual(len(text.splitlines()), 120)

    def test_both_ways_to_create_a_repo_name_their_roles(self):
        bullets = [" ".join(b.split()) for b in re.split(r"^(?=- |\d+\. |#|\n)", self.guide(), flags=re.M)]
        ask = [b for b in bullets if "opsctl job new-repo ask" in b]
        create = [b for b in bullets if "opsctl job repo-create" in b]
        self.assertEqual((len(ask), len(create)), (1, 1))
        for word in ("Qualifier", "owner approves"):
            self.assertIn(word, ask[0])
        for word in ("Builder", "Devops", "--public"):
            self.assertIn(word, create[0])
        self.assertEqual([r for r, c in jobcli.ROLE_CMDS.items() if "new-repo ask" in c], ["qualifier"])
        self.assertEqual([r for r, c in jobcli.ROLE_CMDS.items() if "repo-create" in c], ["builder", "devops"])

    def test_checker_reports_each_unknown_name(self):
        sample = ("Run `opsctl job frobnicate`, `opsctl job proof erase` and `opsctl job progress --text x`.\n"
                  "Set `opsctl job flag set --kind devop`.\n"
                  "\n## Job states\n\n| State | Who |\n|---|---|\n| `limbo` | nobody |\n| `done` | to `need_answers` |\n"
                  "\n## Flags\n\n| Kind | What |\n|---|---|\n| `onfire` | x |\n")
        self.assertEqual(unknown(sample), ["command frobnicate", "command proof erase", "state limbo", "state need_answers",
                                           "flag devop", "flag onfire"])


if __name__ == "__main__":
    unittest.main()
