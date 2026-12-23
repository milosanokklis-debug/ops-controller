"""opsctl ui-lib check: the UI reference library's format, duplicates, images and counts."""
import json
import os
import subprocess
import tempfile
import unittest

from tests import ui_library_fakes as fakes
from tests.ui_library_fakes import entry

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CheckTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def check(self, entries, *argv):
        self.pc = fakes.Pc(self.tmp, entries)
        return self.pc.run("check", *argv)

    def assert_problem(self, entries, *words):
        rc, out, _ = self.check(entries)
        self.assertEqual(rc, 1, out)
        self.assertTrue(any(all(w in line for w in words) for line in out.splitlines()), "%s not in:\n%s" % (words, out))

    def test_AC_1_1_one_good_entry_per_kind_is_ok_with_counts(self):
        rc, out, _ = self.check(fakes.one_of_each())
        self.assertEqual(rc, 0, out)
        self.assertIn("ok", out.splitlines())
        for kind in fakes.HOST:
            self.assertRegex(out, r"(?m)^%s: 1\b.*landing 1" % kind)

    def test_AC_1_2_format_problems_name_the_entry_and_the_field(self):
        without = entry("layouts")
        del without["grid"]
        self.assert_problem([without], "layout-a", "grid")
        for kind, over, word in (
                ("layouts", {"url": "http://layout-a.example.com/"}, "url"),
                ("layouts", {"uses": ["castle"]}, "castle"),
                ("layouts", {"styles": ["groovy-ish"]}, "groovy-ish"),
                ("layouts", {"mode": "dim"}, "mode"),
                ("layouts", {"why": "Nice."}, "why"),
                ("layouts", {"borrow": "x" * 301}, "borrow"),
                ("layouts", {"read_on": "2999-01-01"}, "read_on"),
                ("layouts", {"density": "roomy"}, "density"),
                ("layouts", {"sections": "hero"}, "sections"),
                ("layouts", {"found_on": {"name": "x"}}, "found_on"),
                ("layouts", {"catalog": ["no-such-pattern"]}, "no-such-pattern"),
                ("layouts", {"title": "two\nlines"}, "title"),
                ("layouts", {"surprise": 1}, "surprise"),
                ("navigation", {"phone": ""}, "phone"),
                ("libraries", {"framework": []}, "framework"),
                ("colors", {"mode": "both"}, "mode"),
                ("colors", {"schemes": {"light": dict(fakes.PALETTE, text="black")}}, "text")):
            with self.subTest(over=over):
                e = entry(kind, **over)
                self.assert_problem([e], e["id"], word)

    def test_AC_1_2_a_wrong_contrast_shows_the_right_one(self):
        e = entry("colors", contrast={"light": {"text": 18.9, "muted": 9.9, "on_primary": 7.8}})
        self.assert_problem([e], "color-a", "muted", "5.7")

    def test_AC_1_3_duplicates(self):
        self.assert_problem([entry("layouts"), entry("layouts", "b", url="https://www.layout-a.example.com/pricing")],
                            "layout-b", "layout-a", "host")
        self.assert_problem([entry("layouts"), entry("navigation", id="layout-a")], "layout-a", "id")
        self.assert_problem([entry("libraries"), entry("libraries", "b", url="https://lib-a.example.com")],
                            "lib-b", "lib-a", "url")
        near = dict(fakes.PALETTE, surface="#f4f4f5")
        self.assert_problem([entry("colors"), entry("colors", "b", schemes={"light": near})], "color-b", "color-a", "palette")

    def test_navigation_pattern_is_required_and_unique(self):
        without = entry("navigation")
        without.pop("pattern", None)
        self.assert_problem([without], "nav-a", "missing field pattern")
        self.assert_problem([entry("navigation", pattern="Side rail")], "nav-a", "pattern")
        rail = [entry("navigation", pattern="side-rail"), entry("navigation", "b", pattern="side-rail")]
        self.assert_problem(rail, "nav-b", "nav-a", "pattern")
        self.check(rail[:1])
        own = os.path.join(self.pc.private, "own", "personal", "nav-b")
        os.makedirs(own)
        with open(os.path.join(own, "entry.json"), "w") as f:
            json.dump(rail[1], f)
        rc, out, _ = self.pc.run("check")
        self.assertEqual((rc, "navigation: 2" in out), (0, True), out)

    def test_AC_1_3_two_kinds_may_share_a_site_and_different_palettes_pass(self):
        green = dict(fakes.PALETTE, background="#0b1f16", surface="#123024", text="#ffffff", primary="#7fe0a8",
                     on_primary="#0b1f16", muted="#9fc4b0", border="#1f4a38", accent="#ffd166")
        other = entry("colors", "b", schemes={"light": green},
                      contrast={"light": {"text": 17.2, "muted": 9.0, "on_primary": 10.7}})
        rc, out, _ = self.check([entry("layouts"), entry("navigation", url="https://layout-a.example.com/"),
                                 entry("colors"), other])
        self.assertNotIn("palette", out)
        self.assertNotIn("host", out)
        self.assertEqual(rc, 0, out)

    def test_AC_1_4_media_finds_dead_images_and_folders_with_no_entry(self):
        entries = fakes.one_of_each()
        rc, out, _ = self.check(entries, "--media")
        self.assertEqual(rc, 1)
        self.assertRegex(out, "layout-a: .*desktop.webp.*missing")
        self.assertRegex(out, "nav-a: .*phone.webp.*missing")
        self.assertNotIn("color-a:", out)
        for i in ("layout-a", "nav-a"):
            fakes.write_images(self.pc.private, i)
        rc, out, _ = self.pc.run("check", "--media")
        self.assertEqual(rc, 0, out)
        fakes.write_images(self.pc.private, "nav-a", ["phone"], b"")
        fakes.write_images(self.pc.private, "layout-a", ["desktop"], b"<html>not an image")
        fakes.write_images(self.pc.private, "gone-site")
        rc, out, _ = self.pc.run("check", "--media")
        self.assertEqual(rc, 1)
        self.assertRegex(out, "nav-a: .*phone.webp.*empty")
        self.assertRegex(out, "layout-a: .*desktop.webp.*not a WebP")
        self.assertRegex(out, "gone-site: .*no entry")

    def test_AC_1_5_broken_unsorted_or_misfiled_lines_are_problems(self):
        self.check(fakes.one_of_each())
        path = os.path.join(self.pc.library, "layouts.jsonl")
        with open(path, "a") as f:
            f.write("{broken\n[1]\n")
        rc, out, _ = self.pc.run("check")
        self.assertEqual(rc, 1)
        self.assertIn("layouts.jsonl:2", out)
        self.assertIn("layouts.jsonl:3", out)
        with open(path, "w") as f:
            f.write(json.dumps(entry("layouts", "z")) + "\n" + json.dumps(entry("layouts", "b")) + "\n" +
                    json.dumps(entry("libraries", "zz")) + "\n")
        rc, out, _ = self.pc.run("check")
        self.assertRegex(out, "layout-b: .*sorted")
        self.assertRegex(out, "lib-zz: .*kind")

    def test_AC_1_6_opsctl_dispatches_ui_lib_and_format_md_lists_every_tag(self):
        p = subprocess.run([os.path.join(ROOT, "bin", "opsctl"), "ui-lib", "--help"],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("check", p.stdout)
        from opsctl.uilib import check
        with open(os.path.join(ROOT, "skills", "ui-stages", "library", "FORMAT.md")) as f:
            text = f.read()
        for tag in check.USES + check.STYLES + check.ROLES + check.DENSITIES:
            self.assertIn("`%s`" % tag, text)


if __name__ == "__main__":
    unittest.main()
