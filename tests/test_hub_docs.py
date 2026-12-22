"""docs/hub/opsctl.md is generated from the opsctl parsers and must match them."""
import argparse
import os
import subprocess
import sys
import tempfile
import unittest

from opsctl import cli, jobcli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "gen_hub_docs.py")
DOC = os.path.join("docs", "hub", "opsctl.md")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def run(*args, **env):
    return subprocess.run([sys.executable, SCRIPT] + list(args), env=dict(os.environ, **env),
                          capture_output=True, text=True, timeout=60)


def commands(parser, prefix):
    """(command words, parser) for every subcommand, nested ones included."""
    for a in parser._actions:
        if isinstance(a, argparse._SubParsersAction):
            for name, p in a.choices.items():
                yield prefix + " " + name, p
                yield from commands(p, prefix + " " + name)


def section(doc, command):
    head = "\n### `%s`\n" % command
    assert head in doc, "no section for %s" % command
    return doc.split(head, 1)[1].split("\n### ", 1)[0]


class HubDocsTest(unittest.TestCase):
    def render(self, **env):
        with tempfile.TemporaryDirectory() as tmp:
            r = run("--root", tmp, **env)
            self.assertEqual(r.returncode, 0, r.stderr)
            return read(os.path.join(tmp, DOC))

    def test_committed_doc_is_the_rendering_at_any_width(self):
        narrow, wide = self.render(COLUMNS="40"), self.render(COLUMNS="200")
        self.assertEqual(narrow, wide)
        self.assertEqual(read(os.path.join(ROOT, DOC)), wide)

    def test_every_command_and_visible_flag(self):
        doc = self.render()
        found = list(commands(jobcli.parser(), "opsctl job"))
        found += [(c, p) for c, p in commands(cli.parser(), "opsctl") if c != "opsctl setup"]
        self.assertIn("opsctl job proof run", [c for c, _ in found])
        self.assertIn("`--option LETTER IMAGE NOTE`", section(doc, "opsctl job direction"))
        for command, parser in found:
            body = section(doc, command)
            for a in parser._actions:
                if a.help == argparse.SUPPRESS:
                    for flag in a.option_strings:
                        self.assertNotIn(flag, body)
                elif not isinstance(a, argparse._HelpAction):
                    for flag in a.option_strings:
                        self.assertIn("`%s" % flag, body, command)
        self.assertNotIn("--state-file", doc)
        self.assertIn("`--kind {stalled,question,helpmee,devops}` (required)", section(doc, "opsctl job flag"))
        self.assertIn("`{set,clear}`", section(doc, "opsctl job flag"))
        for name in ("setup", "project", "console", "connections", "browser", "planner-token set"):
            self.assertIn("`opsctl %s`" % name, doc)

    def test_positional_arguments_are_marked_required_or_not(self):
        doc = self.render()
        self.assertIn("`{set,clear}` (required)", section(doc, "opsctl job flag"))
        self.assertIn("`{show,near,ok,record}`\n", section(doc, "opsctl usage"))
        self.assertIn("`paths...` (required)", section(doc, "opsctl job touched"))
        self.assertIn("`cmd...`: ", section(doc, "opsctl job proof run"))

    def test_check_fails_on_an_edited_copy_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run("--root", tmp).returncode, 0)
            path = os.path.join(tmp, DOC)
            self.assertEqual(run("--check", "--root", tmp).returncode, 0)
            with open(path, "a", encoding="utf-8") as f:
                f.write("edited\n")
            before = read(path)
            r = run("--check", "--root", tmp)
            self.assertEqual(r.returncode, 1)
            self.assertIn(DOC, r.stderr)
            self.assertIn("scripts/gen_hub_docs.py", r.stderr)
            self.assertEqual(read(path), before)


if __name__ == "__main__":
    unittest.main()
