"""The Qualifier's handoff template (docs/handoff-template.md) and the checker that a handoff follows it."""
import os
import re
import subprocess
import sys
import unittest

try:
    from tests import handoff_check
except ImportError:  # red: the checker does not exist yet
    handoff_check = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = os.path.join(ROOT, "docs", "handoff-template.md")
FIX = os.path.join(ROOT, "tests", "fixtures")
SECTIONS = ["Goal", "Non-goals", "Context", "Constraints", "Steps", "Done when", "Risks", "Open questions"]


def read(path):
    with open(path) as f:
        return f.read()


def drop_section(text, name):
    """The handoff without its '## <name>' section (heading and body up to the next '## ')."""
    return re.sub(r"(?ms)^## %s\n.*?(?=^## |\Z)" % re.escape(name), "", text)


class Need(unittest.TestCase):
    def setUp(self):
        self.assertTrue(os.path.isfile(DOC), "docs/handoff-template.md is missing")
        self.assertIsNotNone(handoff_check, "tests/handoff_check.py is missing")


class TemplateDocTest(unittest.TestCase):
    def test_AC_1_1_names_base_and_sources(self):
        self.assertTrue(os.path.isfile(DOC), "docs/handoff-template.md is missing")
        doc = read(DOC)
        self.assertIn("## Sources", doc)
        self.assertRegex(doc, r"(?i)\bbase\b")
        for url in ("https://github.com/github/spec-kit", "https://code.claude.com/docs/en/best-practices"):
            self.assertIn(url, doc)

    def test_AC_1_2_template_sections_in_order(self):
        self.assertTrue(os.path.isfile(DOC), "docs/handoff-template.md is missing")
        self.assertIsNotNone(handoff_check, "tests/handoff_check.py is missing")
        block = handoff_check.template_block(read(DOC))
        self.assertEqual(re.findall(r"(?m)^## (.+?)\s*$", block), SECTIONS)
        self.assertEqual(handoff_check.required_sections(), SECTIONS)


class PackageCheckTest(unittest.TestCase):
    def test_opsctl_handoff_checks_the_template_block(self):
        from opsctl import handoff
        block = handoff.template_block(read(DOC))
        self.assertEqual(handoff.problems(block), [])
        got = handoff.problems(block.replace("\n2. ", "\n3. ", 1))
        self.assertIn("step 2 is numbered 3 (steps must run 1..n with no gaps)", got)


class CheckerTest(Need):
    def test_AC_1_3_complete_handoffs_pass(self):
        for name in ("handoff_code.md", "handoff_local.md"):
            self.assertEqual(handoff_check.problems(read(os.path.join(FIX, name))), [], name)

    def test_AC_1_3_realistic_variants_pass(self):
        good = read(os.path.join(FIX, "handoff_code.md"))
        fence = "   ```\n## Goal\n1. not a step\n   ```\n"
        variants = {
            "fenced headings and numbers in a step": good.replace(
                "2. **Add the toggle**", "   Example output:\n" + fence + "2. **Add the toggle**"),
            "Check at column 0": good.replace("   Check: a test written first fails: given a stored",
                                              "Check: a test written first fails: given a stored"),
            "bold Check": good.replace("   Check: a test written first fails: given a stored",
                                       "   **Check:** a test written first fails: given a stored"),
            "CRLF": good.replace("\n", "\r\n"),
        }
        for what, text in variants.items():
            self.assertNotEqual(text, good, what)
            self.assertEqual(handoff_check.problems(text), [], what)

    def test_AC_1_6_unreadable_file(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tests", "handoff_check.py"),
                            os.path.join(self.tmp(), "missing.md")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("missing.md", r.stdout + r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_AC_1_4_each_missing_section_is_named(self):
        good = read(os.path.join(FIX, "handoff_code.md"))
        for name in SECTIONS:
            text = drop_section(good, name)
            self.assertNotIn("## %s\n" % name, text)
            got = handoff_check.problems(text)
            self.assertIn("section '## %s' is missing" % name, got)

    def test_AC_1_5_steps_and_done_when_rules(self):
        good = read(os.path.join(FIX, "handoff_code.md"))
        cases = {
            "skipped number": good.replace("2. **Add the toggle**", "3. **Add the toggle**"),
            "no Check line": good.replace(
                "   Check: a test written first fails: given a stored", "   Note: given a stored"),
            "no checkbox": good.replace("- [ ] ", "- "),
            "no steps": re.sub(r"(?ms)^## Steps\n.*?(?=^## )", "## Steps\nTBD\n\n", good),
        }
        for what, text in cases.items():
            self.assertNotEqual(text, good, what)
            self.assertNotEqual(handoff_check.problems(text), [], what)
        self.assertTrue(any("step 2" in p.lower() for p in handoff_check.problems(cases["skipped number"])))
        self.assertTrue(any("Check:" in p for p in handoff_check.problems(cases["no Check line"])))
        self.assertTrue(any("Done when" in p for p in handoff_check.problems(cases["no checkbox"])))

    def test_each_step_needs_a_proof_line(self):
        good = read(os.path.join(FIX, "handoff_code.md"))
        text = good.replace("   Proof: `npx vitest run src/settings/Settings.test.tsx`\n", "")
        self.assertNotEqual(text, good)
        self.assertEqual(handoff_check.problems(text), ["step 2 has no 'Proof:' line"])
        bold = good.replace("   Proof: `npx vitest run", "   **Proof:** `npx vitest run")
        self.assertEqual(handoff_check.problems(bold), [])

    def test_context_needs_an_evidence_line(self):
        """proof-first step 6: Context has `- Evidence:` with a path:line or a `$ command`."""
        good = read(os.path.join(FIX, "handoff_code.md"))
        line = next(l for l in good.splitlines() if l.startswith("- Evidence:"))
        want = "Context: Evidence needs a file:line or command"
        for bad in ("", "- Evidence: the toggle is missing", "- Evidence: see src/settings/Settings.tsx"):
            self.assertEqual(handoff_check.problems(good.replace(line, bad)), [want], bad)
        for ok in ("- Evidence: `src/settings/Settings.tsx:12-30` has no toggle",
                   "- Evidence: `$ npm test -- settings` shows no dark-mode test"):
            self.assertEqual(handoff_check.problems(good.replace(line, ok)), [], ok)

    def test_AC_1_6_cli_exit_codes(self):
        script = os.path.join(ROOT, "tests", "handoff_check.py")
        ok = subprocess.run([sys.executable, script, os.path.join(FIX, "handoff_local.md")],
                            capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        bad = os.path.join(self.tmp(), "bad.md")
        with open(bad, "w") as f:
            f.write(drop_section(read(os.path.join(FIX, "handoff_local.md")), "Risks"))
        r = subprocess.run([sys.executable, script, bad], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("Risks", r.stdout + r.stderr)

    def tmp(self):
        import tempfile
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        return d.name


if __name__ == "__main__":
    unittest.main()


class SonnetProofTest(Need):
    """The block is tight enough for a Sonnet Qualifier: one good `Check:` example, a named bad one, placeholders
    that say what is required, no repeated instruction."""

    def block(self):
        return handoff_check.template_block(read(DOC))

    def test_good_check_example(self):
        checks = [l for l in self.block().splitlines() if l.strip().startswith("Check:")]
        good = [l for l in checks if re.search(r"given .+, when .+, then .+", l)]
        self.assertEqual(len(good), 1, checks)
        self.assertRegex(good[0], r"`tests/[^`]+`")
        self.assertRegex(good[0], r"fails before the change")

    def test_bad_check_named(self):
        self.assertRegex(read(DOC), r'"Check: it works"|"tests pass"')

    def test_placeholders_say_what_is_required(self):
        self.assertNotRegex(self.block(), r"<\.\.\.>|<command>")

    def test_no_repeated_line(self):
        lines = [l.strip() for l in self.block().splitlines() if l.strip() and not l.startswith(("#", "```"))]
        self.assertEqual(sorted(set(l for l in lines if lines.count(l) > 1)), [])
