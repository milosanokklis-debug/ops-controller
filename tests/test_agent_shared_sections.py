"""F2: the hub-builder sections shared by the hub Builders come from agents/shared/hub-builder.md."""
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANON = os.path.join(ROOT, "agents", "shared", "hub-builder.md")
SCRIPT = os.path.join(ROOT, "scripts", "sync-agent-sections.py")
AGENTS = ("builder.md", "agent-maker.md", "agent-researcher.md", "ui-tokens.md", "ui-components.md", "ui-layout.md", "ui-state.md", "ui-qa.md")
BLOCKS = ("hub-adapter", "plan-drive", "qa-kevin", "critical-gate")


def read(path):
    with open(path) as f:
        return f.read()


def block(text, name):
    m = re.search(r"<!-- shared:%s:start -->\n(.*?)<!-- shared:%s:end -->" % (name, name), text, re.S)
    return m and m.group(1)


def load_sync():
    spec = importlib.util.spec_from_file_location("sync_agent_sections", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class SharedSectionsTest(unittest.TestCase):
    def test_sync_script_covers_the_same_agents(self):
        self.assertEqual(set(load_sync().AGENTS), {a for a in AGENTS})

    def test_every_agent_carries_the_canonical_blocks(self):
        canon = read(CANON)
        for name in BLOCKS:
            want = block(canon, name)
            self.assertTrue(want, "canonical file has no %s block" % name)
            for fname in AGENTS:
                text = read(os.path.join(ROOT, "agents", fname))
                self.assertEqual(text.count("<!-- shared:%s:start -->" % name), 1, "%s: %s" % (fname, name))
                self.assertEqual(text.count("<!-- shared:%s:end -->" % name), 1, "%s: %s" % (fname, name))
                self.assertEqual(block(text, name), want, "%s: %s drifted" % (fname, name))

    def test_checker_names_the_agent_and_block_that_drifted(self):
        sync = load_sync()
        with tempfile.TemporaryDirectory() as tmp:
            for folder in ("agents", os.path.join("docs", "hub")):
                shutil.copytree(os.path.join(ROOT, folder), os.path.join(tmp, folder))
            path = os.path.join(tmp, "agents", "ui-layout.md")
            text = read(path)
            body = block(text, "qa-kevin")
            with open(path, "w") as f:
                f.write(text.replace(body, body.replace("qa-request", "qa-requests", 1)))
            self.assertEqual(sync.check(tmp), ["ui-layout.md: qa-kevin drifted"])
            sync.sync(tmp)
            self.assertEqual(sync.check(tmp), [])

    def test_checker_names_a_missing_block(self):
        sync = load_sync()
        with tempfile.TemporaryDirectory() as tmp:
            for folder in ("agents", os.path.join("docs", "hub")):
                shutil.copytree(os.path.join(ROOT, folder), os.path.join(tmp, folder))
            path = os.path.join(tmp, "agents", "ui-qa.md")
            text = read(path)
            with open(path, "w") as f:
                f.write(text.replace("<!-- shared:plan-drive:end -->", ""))
            self.assertEqual(sync.check(tmp), ["ui-qa.md: plan-drive missing"])

    def test_check_mode_exits_0_on_the_repo(self):
        r = subprocess.run([sys.executable, SCRIPT, "--check"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_shared_file_is_not_installed_as_an_agent(self):
        import argparse
        import io
        from opsctl.setup import Setup
        with tempfile.TemporaryDirectory() as home:
            Setup(argparse.Namespace(dry_run=False), {"HOME": home, "USER": "u", "PATH": "/bin"}, io.StringIO(),
                  here=ROOT).agents()
            got = os.listdir(os.path.join(home, ".claude", "agents"))
        self.assertNotIn("hub-builder.md", got)
        self.assertNotIn("shared", got)


class EarlierFixesBlockTest(unittest.TestCase):
    """590398cf: before review or done, every hub Builder re-checks the fixes that merged while it worked."""

    def test_590398cf_builders_recheck_fixes_merged_meanwhile(self):
        for fname in AGENTS:
            text = " ".join(read(os.path.join(ROOT, "agents", fname)).split())
            self.assertIn("opsctl job touched --since", text, fname)
            before, after = text.split("opsctl job touched --since", 1)
            self.assertIn('base=$(git merge-base origin/<default> HEAD)', before[-400:], fname)
            self.assertLess(before.rindex("base=$(git merge-base"), before.rindex("merge the default branch in"), fname)
        r = subprocess.run([sys.executable, SCRIPT, "--check"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
