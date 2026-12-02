"""Lane required-context folder: <opsctl config dir>/context/*.md."""
import os
import tempfile
import unittest

from opsctl import agents, config

JOB = {"id": "j1", "title": "t", "prompt": "p", "state": "building", "repo": "o/r", "handoff": "h", "mode": "critical"}


def mk(root, names, link=False):
    d = os.path.join(root, "opsctl", "context")
    os.makedirs(d)
    for n in names:
        with open(os.path.join(d, n), "w") as f:
            f.write("x")
    if link:
        os.symlink(os.path.join(d, "a.md"), os.path.join(d, "l.md"))
    return d


class ContextFiles(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)

    def test_sorted_md_only(self):
        d = mk(self.t.name, ["b.md", "a.md", "x.txt", ".h.md"], link=True)
        self.assertEqual(config.context_files({"XDG_CONFIG_HOME": self.t.name}),
                         [os.path.join(d, "a.md"), os.path.join(d, "b.md")])

    def test_missing_and_empty(self):
        env = {"XDG_CONFIG_HOME": self.t.name}
        self.assertEqual(config.context_files(env), [])
        mk(self.t.name, [])
        self.assertEqual(config.context_files(env), [])

    def test_settings_override(self):
        env = {"OPSCTL_SETTINGS": "/t/s.json", "HOME": self.t.name}
        self.assertEqual(os.path.join(os.path.dirname("/t/s.json"), "context"), "/t/context")
        self.assertEqual(config.context_files(env), [])

    def test_settings_override_reads_that_dir(self):
        os.makedirs(os.path.join(self.t.name, "context"))
        open(os.path.join(self.t.name, "context", "a.md"), "w").close()
        env = {"OPSCTL_SETTINGS": os.path.join(self.t.name, "s.json")}
        self.assertEqual(config.context_files(env), [os.path.join(self.t.name, "context", "a.md")])


class Prompts(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)

    def test_qualifier_lists_paths(self):
        d = mk(self.t.name, ["a.md", "b.md"])
        p = agents.prompt("qualifier", JOB, env={"XDG_CONFIG_HOME": self.t.name})
        self.assertIn("Required context", p)
        self.assertIn(os.path.join(d, "a.md"), p)
        self.assertIn(os.path.join(d, "b.md"), p)
        self.assertIn("Required context read:", p)

    def test_builder_passes_to_reviewers(self):
        d = mk(self.t.name, ["a.md"])
        p = agents.prompt("builder", JOB, env={"XDG_CONFIG_HOME": self.t.name})
        self.assertIn(os.path.join(d, "a.md"), p)
        for w in ("kit-code:reviewer", "kit-code:simplicity-reviewer", "kit-code:verifier", "review context read:"):
            self.assertIn(w, p)

    def test_none_is_unchanged(self):
        env = {"XDG_CONFIG_HOME": self.t.name}
        for role in ("qualifier", "builder"):
            self.assertEqual(agents.prompt(role, JOB, env=env), agents.prompt(role, JOB))
            self.assertNotIn("Required context", agents.prompt(role, JOB, env=env))

    def test_lanes_differ(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        mk(self.t.name, ["a.md"])
        mk(other.name, ["z.md"])
        p1 = agents.prompt("builder", JOB, env={"XDG_CONFIG_HOME": self.t.name})
        self.assertNotIn("z.md", p1)
        self.assertIn("z.md", agents.prompt("builder", JOB, env={"XDG_CONFIG_HOME": other.name}))


if __name__ == "__main__":
    unittest.main()
