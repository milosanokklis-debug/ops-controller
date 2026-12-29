"""Job aa34a934: on a board with a project manager (PM) every way to the owner goes through the PM (docs/hub/pm.md,
"Ways to the owner")."""
import ast
import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = os.path.join(ROOT, "docs", "hub", "pm.md")
HEADING = "## Ways to the owner"
OWNER_CALLS = {"add_owner_todo", "ask_branch_repair", "propose_project", "propose_efficiency", "_ask_owner", "_pm_helpmee",
               "raise_question", "ask_for_the_pm"}


def _constant(node):
    return node.value if isinstance(node, ast.Constant) else None


def _reaches_owner(call):
    """The call asks the owner, sets a HELPMEE, or may do so: an audience or a flag kind that is not written out counts."""
    name = getattr(call.func, "attr", getattr(call.func, "id", None))
    if name in OWNER_CALLS:
        return True
    if name in ("ask", "_post_question"):
        said = [k.value for k in call.keywords if k.arg == "audience"]
        return bool(said) and _constant(said[0]) != "steven"
    if name == "set_flag":
        kind = _constant(call.args[1]) if len(call.args) > 1 else None
        return kind in (None, "helpmee")
    return False


def ways():
    """{(file, function)} of every call in opsctl/ that can reach the owner; the hub client itself only carries them."""
    found = set()
    for path in glob.glob(os.path.join(ROOT, "opsctl", "**", "*.py"), recursive=True):
        name = os.path.relpath(path, ROOT)
        if name == "opsctl/hub.py":
            continue
        with open(path) as f:
            tree = ast.parse(f.read())
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and any(isinstance(n, ast.Call) and _reaches_owner(n) for n in ast.walk(fn)):
                found.add((name, fn.name))
    return found


def table():
    """The rows of the doc's table: [way, where, with a PM, without one]."""
    with open(DOC) as f:
        text = f.read()
    if HEADING not in text:
        return []
    lines = text.split(HEADING, 1)[1].split("\n## ")[0].splitlines()
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in lines if line.startswith("|")]
    return rows[2:]


class TheList(unittest.TestCase):
    def test_every_call_that_reaches_the_owner_is_in_the_table(self):
        listed = {(path, fn) for _, where, *_ in table()
                  for path, fns in re.findall(r"`(opsctl/[\w/]+\.py)`((?:,? `\w+`)+)", where) for fn in re.findall(r"`(\w+)`", fns)}
        self.assertEqual(sorted(ways() - listed), [], "new ways to the owner: add them to docs/hub/pm.md, 'Ways to the owner'")
        self.assertEqual(sorted(listed - ways()), [], "the table names code that no longer reaches the owner")

    def test_every_row_says_what_happens_with_and_without_a_pm(self):
        rows = table()
        self.assertTrue(rows, "docs/hub/pm.md has no table under %r" % HEADING)
        for row in rows:
            self.assertEqual(len(row), 4, row)
            self.assertTrue(all(row), row)

    def test_the_hubs_own_ways_are_listed(self):
        text = "\n".join(" | ".join(r) for r in table())
        for way in ("auto-retry", "branch repair", "sign-in", "Approval", "proposal", "Job dead", "PC offline", "summary"):
            self.assertIn(way.lower(), text.lower())


if __name__ == "__main__":
    unittest.main()
