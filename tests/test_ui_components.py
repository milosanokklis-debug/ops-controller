"""scripts/ui_components.py: check-source and check-matrix on the good and bad fixtures."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "scripts", "ui_components.py")
FIX = os.path.join(ROOT, "tests", "fixtures", "ui_components")
TOKENS = os.path.join(FIX, "tokens.json")


def run(*args):
    p = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)
    return p.returncode, p.stdout.strip()


class CheckSourceTest(unittest.TestCase):
    def test_good_source_is_ok(self):
        self.assertEqual(run("check-source", os.path.join(FIX, "good", "Button.tsx")), (0, "ok"))

    def test_bad_source_names_each_literal_with_file_and_line(self):
        path = os.path.join(FIX, "bad", "Button.tsx")
        code, out = run("check-source", path)
        self.assertEqual(code, 1)
        self.assertIn("%s:2: hard-coded arbitrary bg-[#fff]" % path, out)
        self.assertIn("%s:2: hard-coded color #3b82f6" % path, out)
        self.assertIn("%s:2: hard-coded length 13px" % path, out)
        self.assertNotIn("color #fff", out)

    def test_comments_var_theme_zero_and_percent_are_allowed(self):
        src = ('// color: #fff 13px\n/* rgb(0 0 0)\n 2rem */\n'
               'a { padding: var(--space-2); margin: theme(spacing.4) 0 100%; width: w-[var(--w)]; transition: 0s }\n'
               'b data-[state=open]:bg-primary aria-[current=page]:border [&[data-x]>svg]:rotate-180\n'
               'x = "https://example.com/a" // ok 5ms\n')
        with tempfile.NamedTemporaryFile("w", suffix=".css", delete=False) as f:
            f.write(src)
        try:
            self.assertEqual(run("check-source", f.name), (0, "ok"))
        finally:
            os.unlink(f.name)

    def test_each_literal_kind_is_flagged(self):
        src = "a rgb(1 2 3)\nb oklch(0.5 0.1 20)\nc 2rem\nd 1.5em\ne 200ms\nf 1s\ng w-[calc(100%-4px)]\nh 1px\ni top:-4px\n"
        with tempfile.NamedTemporaryFile("w", suffix=".css", delete=False) as f:
            f.write(src)
        try:
            code, out = run("check-source", f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual(code, 1)
        self.assertEqual([ln.split(":")[1] for ln in out.splitlines()], list("123456789"), out)

    def test_missing_file_exits_1(self):
        code, out = run("check-source", os.path.join(FIX, "nope.tsx"))
        self.assertEqual(code, 1)
        self.assertIn("nope.tsx", out)


class CheckMatrixTest(unittest.TestCase):
    def test_good_matrix_is_ok_with_and_without_tokens(self):
        path = os.path.join(FIX, "good", "button.matrix.json")
        self.assertEqual(run("check-matrix", path), (0, "ok"))
        self.assertEqual(run("check-matrix", path, "--tokens", TOKENS), (0, "ok"))

    def test_bad_matrix_names_missing_cells_and_unknown_token(self):
        path = os.path.join(FIX, "bad", "button.matrix.json")
        code, out = run("check-matrix", path)
        self.assertEqual(code, 1)
        self.assertIn("destructive/disabled: missing", out)
        self.assertIn("primary/hover: missing", out)
        self.assertNotIn("color.nonexistent", out)
        code, out = run("check-matrix", path, "--tokens", TOKENS)
        self.assertEqual(code, 1)
        self.assertIn("secondary/default: unknown token color.nonexistent", out)

    def test_required_states_and_empty_token_lists(self):
        import json
        m = {"component": "X", "variants": ["a"], "states": ["default", "hover"],
             "cells": {"a/default": {"tokens": []}, "a/hover": {"tokens": ["color.primary"]}}}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
            json.dump(m, f)
        try:
            code, out = run("check-matrix", f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual(code, 1)
        for want in ("states: missing focus-visible", "states: missing active", "states: missing disabled",
                     "a/default: no token"):
            self.assertIn(want, out)

    def test_not_json_exits_1(self):
        code, out = run("check-matrix", os.path.join(FIX, "bad", "Button.tsx"))
        self.assertEqual(code, 1)
        self.assertIn("Button.tsx", out)


if __name__ == "__main__":
    unittest.main()
