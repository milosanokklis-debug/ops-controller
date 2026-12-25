"""F5: the five ui-stage agent files are rendered from agents-src/ui-stage.md.tmpl."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GEN = os.path.join(ROOT, "scripts", "gen_ui_stages.py")
STAGES = ("tokens", "components", "layout", "state", "qa")


def run(script, *args):
    return subprocess.run([sys.executable, script, *args], capture_output=True, text=True)


def edit(path, old, new):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    assert old in text, "%s has no %r" % (path, old)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text.replace(old, new, 1))


class GeneratedTest(unittest.TestCase):
    def copy(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for top in ("agents", "agents-src", "scripts"):
            shutil.copytree(os.path.join(ROOT, top), os.path.join(tmp.name, top))
        return tmp.name

    def test_81b8aaf9_the_committed_files_match_the_template(self):
        r = run(GEN, "--check")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_81b8aaf9_check_names_the_hand_edited_file_and_a_run_restores_it(self):
        for stage in STAGES:
            with self.subTest(stage):
                root = self.copy()
                name = "ui-%s.md" % stage
                edit(os.path.join(root, "agents", name), "## Never\n", "## Never\nhand edit\n")
                r = run(GEN, "--check", "--root", root)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(name, r.stderr)
                self.assertEqual([s for s in STAGES if "ui-%s.md" % s in r.stderr], [stage])
                self.assertEqual(run(GEN, "--root", root).returncode, 0)
                self.assertEqual(run(GEN, "--check", "--root", root).returncode, 0)

    def test_81b8aaf9_a_shared_block_edit_then_sync_agrees_with_the_generator(self):
        root = self.copy()
        edit(os.path.join(root, "agents", "shared", "hub-builder.md"), "`Drive: plan` changes nothing.", "EDITED.")
        self.assertEqual(run(GEN, "--check", "--root", root).returncode, 1)
        r = run(os.path.join(root, "scripts", "sync-agent-sections.py"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = run(GEN, "--check", "--root", root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_81b8aaf9_a_block_for_an_unknown_stage_is_refused(self):
        root = self.copy()
        edit(os.path.join(root, "agents-src", "ui-stage.md.tmpl"), "{{#qa}}", "{{#qaa}}")
        r = run(GEN, "--root", root)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("qaa", r.stderr)


if __name__ == "__main__":
    unittest.main()
