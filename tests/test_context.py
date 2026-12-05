"""Lane required-context folder: <opsctl config dir>/context/*.md."""
import contextlib
import io
import json
import os
import tempfile
import unittest

from opsctl import agents, config, settings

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

    def test_control_chars_skipped(self):
        d = mk(self.t.name, ["a.md", "x\ny.md"])
        self.assertEqual(config.context_files({"XDG_CONFIG_HOME": self.t.name}), [os.path.join(d, "a.md")])

    def test_missing_and_empty(self):
        env = {"XDG_CONFIG_HOME": self.t.name}
        self.assertEqual(config.context_files(env), [])
        mk(self.t.name, [])
        self.assertEqual(config.context_files(env), [])

    def test_settings_override_reads_that_dir(self):
        os.makedirs(os.path.join(self.t.name, "context"))
        open(os.path.join(self.t.name, "context", "a.md"), "w").close()
        env = {"OPSCTL_SETTINGS": os.path.join(self.t.name, "s.json")}
        self.assertEqual(config.context_files(env), [os.path.join(self.t.name, "context", "a.md")])


def put(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    return path


class ContextSources(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.r = self.t.name
        self.env = {"OPSCTL_SETTINGS": os.path.join(self.r, "s.json"), "HOME": self.r}
        config._warned.clear()

    def sources(self, *s):
        put(self.env["OPSCTL_SETTINGS"], json.dumps({"context_sources": list(s)}))

    def files(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            out = config.context_files(self.env)
        return out, err.getvalue()

    def test_settings_load(self):
        self.assertEqual(settings.load({"OPSCTL_SETTINGS": os.path.join(self.r, "none.json")})["context_sources"], [])
        self.sources("~/a.md", "/b")
        self.assertEqual(settings.load(self.env)["context_sources"], ["~/a.md", "/b"])
        for bad in ("x", [1], [""], ["a\nb"]):
            put(self.env["OPSCTL_SETTINGS"], json.dumps({"context_sources": bad}))
            with self.assertRaises(settings.SettingsError):
                settings.load(self.env)

    def test_file_folder_order_and_filters(self):
        a = put(os.path.join(self.r, "context", "a.md"))
        x = put(os.path.join(self.r, "src", "x.txt"))
        f = os.path.join(self.r, "folder")
        put(os.path.join(f, "c.md"))
        put(os.path.join(f, "b.md"))
        put(os.path.join(f, ".h.md"))
        put(os.path.join(f, "sub", "d.md"))
        put(os.path.join(self.r, "elsewhere.md"))
        os.symlink(os.path.join(self.r, "elsewhere.md"), os.path.join(f, "link.md"))
        self.sources(x, f)
        self.assertEqual(self.files()[0], [a, x, os.path.join(f, "b.md"), os.path.join(f, "c.md")])

    def test_tilde_expands(self):
        x = put(os.path.join(self.r, "x.md"))
        self.sources("~/x.md")
        self.assertEqual(self.files()[0], [x])

    def test_missing_warned_once(self):
        a = put(os.path.join(self.r, "context", "a.md"))
        self.sources(os.path.join(self.r, "gone.md"))
        out, err = self.files()
        self.assertEqual(out, [a])
        self.assertIn("opsctl: context_sources: skipped %s: " % os.path.join(self.r, "gone.md"), err)
        self.assertEqual(self.files()[1], "")

    def test_bad_settings_keep_context_folder(self):
        a = put(os.path.join(self.r, "context", "a.md"))
        put(self.env["OPSCTL_SETTINGS"], json.dumps({"context_sources": "x"}))
        out, err = self.files()
        self.assertEqual(out, [a])
        self.assertIn("skipped settings", err)

    def test_duplicates_dropped_by_real_path(self):
        a = put(os.path.join(self.r, "context", "a.md"))
        x = put(os.path.join(self.r, "f", "x.md"))
        self.sources(x, x, os.path.join(self.r, "f"), os.path.join(self.r, "context"), os.path.join(self.r, "f", "..", "f", "x.md"))
        self.assertEqual(self.files()[0], [a, x])

    def test_symlink_entry_to_file_followed_to_folder_refused(self):
        real = put(os.path.join(self.r, "real", "r.md"))
        ln = os.path.join(self.r, "ln.md")
        os.symlink(real, ln)
        dl = os.path.join(self.r, "dl")
        os.symlink(os.path.join(self.r, "real"), dl)
        self.sources(ln, dl, dl + "/", dl + "/.")
        out, err = self.files()
        self.assertEqual(out, [ln])
        self.assertIn("skipped %s" % dl, err)
        self.assertIn("skipped %s/" % dl, err)
        self.assertIn("skipped %s/." % dl, err)

    def test_qualifier_prompt_lists_source_after_context(self):
        a = put(os.path.join(self.r, "context", "a.md"))
        x = put(os.path.join(self.r, "x.md"))
        self.sources(x)
        p = agents.prompt("qualifier", JOB, env=self.env)
        self.assertIn("- %s\n- %s" % (a, x), p)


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
            self.assertEqual(agents.prompt(role, JOB, env=env), agents.prompt(role, JOB, env={"XDG_CONFIG_HOME": self.t.name + "/none"}))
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
