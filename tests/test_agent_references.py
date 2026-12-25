"""Every opsctl command and repo path an agent definition names exists."""
import functools
import glob
import os
import re
import unittest

from opsctl import cli, concierge_cli, connections, console_cli, jobcli, projectcli
from opsctl.uilib import cli as uilib
from tests.test_hub_guide import subcommands, unknown

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GROUPS = {"job": jobcli, "project": projectcli, "console": console_cli, "concierge": concierge_cli,
          "connections": connections, "ui-lib": uilib}
INSTALLED = "~/.claude/"
PATH = re.compile(r"(?<![\w./~<>$*-])(?:~/\.claude/)?(?:agents|docs|opsctl|plugins|scripts|skills|tests)/[\w./<>*-]*")
NOT_IN_THIS_REPO = {
    "docs/hub-improver/system.md": "hub-improver's own notes; its first run writes them",
    "tests/test_prefs.py": "the example in the handoff template",
}


@functools.cache
def commands(group):
    """The parsers of a group's commands, by name; "" is the top level."""
    return subcommands((GROUPS[group] if group else cli).parser())


def missing_commands(text):
    """Each command `text` names that no parser has: `opsctl job <x>` anywhere, the other groups with a command after
    them, and every level of a backticked `opsctl ...`."""
    flat = " ".join(text.split())
    bad = set(unknown(flat))
    names = re.findall(r"`opsctl((?: [a-z][a-z-]*)+)", flat)
    names += re.findall(r"opsctl( (?:project|console|concierge|ui-lib) [a-z][a-z-]*)", flat)
    for words in map(str.split, names):
        group = words[0] if words[0] in GROUPS else ""
        choices, rest = commands(group), words[1:] if group else words
        for word in rest:
            if not choices:
                break
            if word not in choices:
                bad.add("opsctl " + " ".join(words))
                break
            choices = subcommands(choices[word])
    return sorted(bad)


def missing_paths(text):
    """Each repo path `text` names that is not in the tree; `<placeholder>` parts match any name."""
    bad = set()
    for path in PATH.findall(text):
        path = path.rstrip(".")
        local = path.removeprefix(INSTALLED)
        pattern = re.sub(r"<[^>]*>", "*", local)
        if path not in NOT_IN_THIS_REPO and not glob.glob(os.path.join(ROOT, pattern)):
            bad.add(path)
    return sorted(bad)


class AgentReferencesTest(unittest.TestCase):
    def test_every_agent_names_only_commands_and_paths_that_exist(self):
        files = sorted(glob.glob(os.path.join(ROOT, "agents", "*.md")))
        self.assertGreater(len(files), 25)
        for path in files:
            with self.subTest(agent=os.path.basename(path)), open(path, encoding="utf-8") as f:
                text = f.read()
                self.assertEqual((missing_commands(text), missing_paths(text)), ([], []))

    def test_a_missing_command_or_path_is_reported(self):
        self.assertEqual(missing_commands("Run `opsctl job\nfrobnicate`, `opsctl console project erase <id>`, "
                                          "`opsctl vanish` or opsctl project nope. `opsctl job proof run --step 1`"),
                         ["command frobnicate", "opsctl console project erase", "opsctl job frobnicate",
                          "opsctl project nope", "opsctl vanish"])
        self.assertEqual(missing_paths("`scripts/verify.sh`, `scripts/gone.py`, docs/gone.md. `~/.claude/skills/gone/x.md` "
                                       "`docs/agent-improver/<name>.md` `docs/gone/<name>.md` `tests/gone.py`"),
                         ["docs/gone.md", "docs/gone/<name>.md", "scripts/gone.py", "tests/gone.py",
                          "~/.claude/skills/gone/x.md"])


if __name__ == "__main__":
    unittest.main()
