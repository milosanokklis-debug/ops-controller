"""Per-lane browser, step 6: the agents' rules and the owner's steps name what the code offers."""
import pathlib
import re
import unittest

from opsctl import browser, jobcli

ROOT = pathlib.Path(__file__).resolve().parent.parent
AGENTS = ("agents/devops.md", "agents/bigbosssteven.md", "agents/lane-console.md")
DOCS = AGENTS + ("docs/owner-steps.md", "docs/design.md", "README.md", "CHANGELOG.md")


def text(name):
    return " ".join((ROOT / name).read_text().split())


def commands(parser):
    return next(a.choices for a in parser._actions if hasattr(a, "choices") and isinstance(a.choices, dict))


class BrowserDocs(unittest.TestCase):
    def test_steven_sends_web_steps_to_devops_and_answers_no_browser_question(self):
        t = text("agents/bigbosssteven.md")
        self.assertIn("a web step on an allowed site goes to devops", t)
        self.assertIn("Never answer a `HELPMEE (browser", t)

    def test_the_console_keeps_logins_with_the_owner_but_for_devops_browser(self):
        t = text("agents/lane-console.md")
        self.assertIn("A message marked (via the concierge, spoken) never confirms a browser write", " ".join(t.split()))
        self.assertNotIn("Re-auth is always an owner action", t)
        self.assertIn("A login stays the owner's action, except what Devops' lane browser covers", t)
        self.assertIn("`HELPMEE (browser ...)`", t)
        self.assertIn("never run a login yourself", t)

    def test_every_browser_command_in_the_docs_exists(self):
        known = {"opsctl browser": commands(browser.parser()),
                 "opsctl job browser": commands(commands(jobcli.parser())["browser"])}
        seen = {k: set() for k in known}
        for name in DOCS:
            for prefix, rest in re.findall(r"(opsctl (?:job )?browser) ([a-z][^`]*)`", text(name)):
                for sub in rest.split()[0].split("|"):
                    self.assertIn(sub, known[prefix], (name, rest))
                    seen[prefix].add(sub)
                    options = [o for a in known[prefix][sub]._actions for o in a.option_strings]
                    for flag in re.findall(r"--[a-z-]+", rest):
                        self.assertIn(flag, options, (name, rest))
        self.assertEqual(seen, {k: set(v) for k, v in known.items()})

    def test_the_owners_steps_show_each_command_for_the_hub_lane(self):
        section = text("docs/owner-steps.md").split("## A signed-in browser for Devops")[1].split(" ## ")[0]
        for sub in commands(browser.parser()):
            self.assertIn("OPSCTL_INSTANCE=hub opsctl browser " + sub, section)
        self.assertIn("Without `OPSCTL_INSTANCE` they act on the default lane", section)

    def test_the_owners_steps_cover_the_sites_left_out_and_design_the_limits(self):
        steps = text("docs/owner-steps.md")
        for host in list(browser.SITES) + list(browser.BARRED):
            self.assertIn(host, steps)
        self.assertIn("guard rails: agents of one OS user share that user's file access", text("docs/design.md"))


if __name__ == "__main__":
    unittest.main()
