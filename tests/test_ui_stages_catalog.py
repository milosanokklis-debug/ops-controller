"""ui-stages catalog: the validator (scripts/check_ui_catalog.py) on good and bad fixtures."""
import datetime
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "check_ui_catalog.py")
FIX = os.path.join(ROOT, "tests", "fixtures", "ui_stages")
GOOD = os.path.join(FIX, "good", "catalog")
BAD = os.path.join(FIX, "bad")


def load():
    spec = importlib.util.spec_from_file_location("check_ui_catalog", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class ValidatorTest(unittest.TestCase):
    def test_good_fixture_has_no_problems(self):
        self.assertEqual(load().validate(GOOD), [])

    def test_each_bad_rule_names_its_file(self):
        problems = load().validate(BAD)
        cases = {"no-source.md": "source", "http-source.md": "source", "gpl-copied.md": "license",
                 "bad-read-on.md": "read_on", "missing-heading.md": "## Check", "id-mismatch.md": "id",
                 "no-index-line.md": "index", "ghost.md": "no file", "colors": "unknown stage"}
        for name, word in cases.items():
            hits = [p for p in problems if name in p]
            self.assertTrue(hits, "no problem names %s in %s" % (name, problems))
            self.assertTrue(any(word in p.split(": ", 1)[1] for p in hits), "%s: %s" % (word, hits))

    def test_future_read_on_is_a_problem(self):
        mod = load()
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(GOOD, os.path.join(d, "catalog"))
            path = os.path.join(d, "catalog", "tokens", "css-vars.md")
            future = (datetime.date.today() + datetime.timedelta(days=2)).isoformat()
            with open(path) as f:
                text = f.read().replace("read_on: 2026-12-16", "read_on: " + future)
            with open(path, "w") as f:
                f.write(text)
            problems = mod.validate(os.path.join(d, "catalog"))
        self.assertTrue(any("css-vars.md" in p and "future" in p for p in problems), problems)

    def test_long_index_line_is_a_problem(self):
        mod = load()
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(GOOD, os.path.join(d, "catalog"))
            idx = os.path.join(d, "catalog", "tokens", "index.md")
            with open(idx) as f:
                text = f.read().replace("generated from the tokens", "x" * 160)
            with open(idx, "w") as f:
                f.write(text)
            problems = mod.validate(os.path.join(d, "catalog"))
        self.assertTrue(any("index.md" in p and "160" in p for p in problems), problems)

    def test_cli_exit_codes(self):
        run = lambda root: subprocess.run([sys.executable, SCRIPT, root], capture_output=True, text=True)
        self.assertEqual(run(GOOD).returncode, 0)
        bad = run(BAD)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("gpl-copied.md", bad.stdout + bad.stderr)



SKILL_DIR = os.path.join(ROOT, "skills", "ui-stages")


class MinimumTest(unittest.TestCase):
    def test_tokens_stage_with_fewer_than_30_entries_is_a_problem(self):
        mod = load()
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(GOOD, os.path.join(d, "catalog"))
            os.makedirs(os.path.join(d, "catalog", "qa"))
            with open(os.path.join(d, "catalog", "qa", "index.md"), "w") as f:
                f.write("# QA\n")
            root = os.path.join(d, "catalog")
            self.assertEqual(mod.validate(root), [])
            problems = mod.validate(root, {"tokens": mod.MINIMUMS["tokens"]})
        self.assertEqual(mod.MINIMUMS["tokens"], 30)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("tokens", problems[0])
        self.assertIn("30", problems[0])



TOPICS = ("dtcg-", "style-dictionary-", "tailwind-theme-", "shadcn-", "radix-", "oklch-", "type-", "spacing-",
          "radius-", "shadow-", "motion-", "dark-", "contrast-")


class RealTokensCatalogTest(unittest.TestCase):
    folder = os.path.join(ROOT, "skills", "ui-stages", "catalog", "tokens")

    def ids(self):
        return sorted(f[:-3] for f in os.listdir(self.folder) if f.endswith(".md") and f != "index.md")

    def test_real_tokens_catalog_has_30_entries(self):
        mod = load()
        self.assertGreaterEqual(len(self.ids()), 30)
        self.assertEqual(mod.validate(os.path.join(SKILL_DIR, "catalog"), mod.MINIMUMS), [])
        run = subprocess.run([sys.executable, SCRIPT], capture_output=True, text=True)
        self.assertEqual((run.returncode, run.stdout.strip()), (0, "ok"), run.stdout)

    def test_every_entry_has_an_https_source_and_every_topic_is_covered(self):
        for stem in self.ids():
            with open(os.path.join(self.folder, stem + ".md"), encoding="utf-8") as f:
                self.assertRegex(f.read(), r"\nsource: https://\S+\n", stem)
        for topic in TOPICS:
            self.assertTrue(any(i.startswith(topic) for i in self.ids()), topic)


class SkillTest(unittest.TestCase):
    def test_real_catalog_is_valid_and_has_every_stage(self):
        mod = load()
        catalog = os.path.join(SKILL_DIR, "catalog")
        self.assertEqual(mod.validate(catalog), [])
        for stage in mod.STAGES:
            self.assertTrue(os.path.isfile(os.path.join(catalog, stage, "index.md")), stage)

    def test_skill_names_the_ledger_and_the_entry_format(self):
        mod = load()
        with open(os.path.join(SKILL_DIR, "SKILL.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertTrue(text.startswith("---\nname: ui-stages\ndescription: "), text[:80])
        self.assertLess(len(text.splitlines()), 160)
        for name in ("STAGES.md", "tokens.json", "components.md", "routes.md", "data.md", "qa-report.md",
                     "smallest missing piece", "index.md", "DTCG", "## Sources"):
            self.assertIn(name, text)
        for item in mod.FIELDS + mod.HEADINGS + mod.COPY_LICENSES + mod.STAGES:
            self.assertIn(item, text)

    def test_entry_template_passes_the_validator(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "tokens"))
            with open(os.path.join(SKILL_DIR, "entry-template.md"), encoding="utf-8") as f:
                text = f.read()
            with open(os.path.join(d, "tokens", "my-entry.md"), "w") as f:
                f.write(text.replace("<id>", "my-entry"))
            with open(os.path.join(d, "tokens", "index.md"), "w") as f:
                f.write("# Tokens\n\n- [my-entry](my-entry.md): fixture\n")
            problems = load().validate(d)
        self.assertEqual(problems, [])

    def test_components_minimum_is_40(self):
        mod = load()
        self.assertEqual(mod.MINIMUMS["components"], 40)
        with tempfile.TemporaryDirectory() as d:
            folder = os.path.join(d, "components")
            os.makedirs(folder)
            with open(os.path.join(GOOD, "tokens", "css-vars.md"), encoding="utf-8") as f:
                text = f.read()
            lines = ["# Components", ""]
            for i in range(39):
                name = "entry-%02d" % i
                with open(os.path.join(folder, name + ".md"), "w") as f:
                    f.write(text.replace("id: css-vars", "id: " + name))
                lines.append("- [%s](%s.md): fixture" % (name, name))
            with open(os.path.join(folder, "index.md"), "w") as f:
                f.write("\n".join(lines) + "\n")
            problems = mod.validate(d, {"components": 40})
        self.assertIn("components: 39 entries, needs at least 40", problems)

    def test_layout_minimum_is_25(self):
        mod = load()
        self.assertEqual(mod.MINIMUMS.get("layout"), 25)
        with tempfile.TemporaryDirectory() as d:
            folder = os.path.join(d, "layout")
            os.makedirs(folder)
            with open(os.path.join(GOOD, "tokens", "css-vars.md"), encoding="utf-8") as f:
                text = f.read()
            lines = ["# Layout", ""]
            for i in range(25):
                name = "entry-%02d" % i
                with open(os.path.join(folder, name + ".md"), "w") as f:
                    f.write(text.replace("id: css-vars", "id: " + name))
                lines.append("- [%s](%s.md): fixture" % (name, name))
            with open(os.path.join(folder, "index.md"), "w") as f:
                f.write("\n".join(lines) + "\n")
            self.assertEqual(mod.validate(d, {"layout": 25}), [])
            os.remove(os.path.join(folder, "entry-24.md"))
            problems = mod.validate(d, {"layout": mod.MINIMUMS.get("layout", 25)})
        self.assertIn("layout: 24 entries, needs at least 25", problems)

    def test_a_folder_named_like_an_entry_is_a_problem_not_a_crash(self):
        with tempfile.TemporaryDirectory() as d:
            shutil.copytree(GOOD, os.path.join(d, "catalog"))
            os.makedirs(os.path.join(d, "catalog", "tokens", "odd.md"))
            problems = load().validate(os.path.join(d, "catalog"))
        self.assertTrue(any("odd.md" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
