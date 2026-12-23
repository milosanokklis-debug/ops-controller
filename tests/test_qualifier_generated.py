import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "gen_qualifiers.py")
FILES = {"job": "qualifier.md", "project": "project-qualifier.md"}


def load():
    spec = importlib.util.spec_from_file_location("gen_qualifiers", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class GeneratedTest(unittest.TestCase):
    def test_render_equals_committed(self):
        gen = load()
        tmpl = read("agents-src", "qualifier.md.tmpl")
        for variant, name in FILES.items():
            self.assertEqual(gen.render(tmpl, variant), read("agents", name), name)

    def test_shared_lines_in_both(self):
        gen = load()
        tmpl = read("agents-src", "qualifier.md.tmpl")
        outs = [gen.render(tmpl, v).splitlines() for v in FILES]
        shared = []
        skip = False
        for line in tmpl.splitlines():
            if re.match(r"\{\{#(job|project)\}\}$", line):
                skip = True
            elif re.match(r"\{\{/(job|project)\}\}$", line):
                skip = False
            elif not skip and line.strip() and "{{" not in line:
                shared.append(line)
        self.assertGreater(len(shared), 100)
        for out in outs:
            for line in shared:
                self.assertIn(line, out)

    def test_shared_edit_changes_both(self):
        gen = load()
        tmpl = read("agents-src", "qualifier.md.tmpl")
        line = "## Reading"
        self.assertIn(line + "\n", tmpl)
        edited = tmpl.replace(line + "\n", "## Reading EDITED\n")
        for v in FILES:
            self.assertIn("## Reading EDITED", gen.render(edited, v))

    def test_stage_agent_routing_in_both(self):
        gen = load()
        tmpl = read("agents-src", "qualifier.md.tmpl")
        for v in FILES:
            out = gen.render(tmpl, v)
            for needle in ("Requested agent:", "agent_mismatch", "~/.claude/skills/ui-stages/SKILL.md",
                           "catalog/<stage>/index.md", "(not installed here)",
                           "ui-tokens", "ui-components", "ui-layout", "ui-state", "ui-qa",
                           "agent-maker|agent-researcher|ui-tokens|ui-components|ui-layout|ui-state|ui-qa"):
                self.assertIn(needle, out, "%s: %s" % (v, needle))
            builder = [l for l in out.splitlines() if "`ui-builder` only when" in l]
            self.assertTrue(builder, v)
            self.assertIn("deprecated", " ".join(builder).lower())
            forge = [l for l in out.splitlines() if "`ui-forge` for a new site" in l]
            self.assertTrue(forge, v)
            self.assertIn("deprecated", out[out.index("`ui-forge` for a new site"):].split(".")[0])
            self.assertIn("(withheld: not a valid agent)", out)

    def test_agent_maker_jobs_bring_the_catalog_repos(self):
        gen = load()
        tmpl = read("agents-src", "qualifier.md.tmpl")
        for v in FILES:
            out = gen.render(tmpl, v)
            self.assertIn("   - An agent-maker job", out, v)
            start = out.index("   - An agent-maker job")
            para = " ".join(out[start:].split("\n   - ", 1)[0].split())
            for want in ("--related-repo milosanokklis-debug/personal-planner", "milosanokklis-debug/ops-hub",
                         "new Builder", "Agents tab", "Make a workflow:"):
                self.assertIn(want, para, "%s: %s" % (v, want))

    def test_check_cli(self):
        run = lambda d: subprocess.run(
            [sys.executable, SCRIPT, "--check", "--root", d], capture_output=True, text=True)
        self.assertEqual(subprocess.run([sys.executable, SCRIPT, "--check"], capture_output=True).returncode, 0)
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(os.path.join(ROOT, "agents-src"), os.path.join(d, "agents-src"))
            os.makedirs(os.path.join(d, "agents"))
            for name in FILES.values():
                shutil.copy(os.path.join(ROOT, "agents", name), os.path.join(d, "agents", name))
            self.assertEqual(run(d).returncode, 0)
            with open(os.path.join(d, "agents", "qualifier.md"), "a") as f:
                f.write("drift\n")
            r = run(d)
            self.assertEqual(r.returncode, 1)
            self.assertIn("qualifier.md", r.stderr)


if __name__ == "__main__":
    unittest.main()
