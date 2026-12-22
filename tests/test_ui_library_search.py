"""opsctl ui-lib search, show and pick: filters, short output, variety and memory of recent picks."""
import json
import os
import re
import tempfile
import unittest

from tests import ui_library_fakes as fakes
from tests.ui_library_fakes import entry

STYLES = ["minimal", "bold", "editorial", "playful"]
USES = ["dashboard", "landing"]


def forty():
    return [entry("layouts", "%02d" % n, uses=[USES[n % 2]], styles=[STYLES[n % 4], "airy"], title="T" * 80,
                  borrow="b" * 300, mode="dark" if n % 5 == 0 else "light") for n in range(40)]


class SearchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.pc = fakes.Pc(self.tmp, forty())

    def search(self, *argv, kind="layouts"):
        rc, out, err = self.pc.run("search", "--kind", kind, *argv)
        self.assertEqual(rc, 0, out + err)
        return out, re.findall(r"(?m)^((?:layout|color|lib)-\S+)", out)

    def test_AC_4_1_results_match_and_stay_within_2000_characters(self):
        for i in range(40):
            fakes.write_images(self.pc.private, "layout-%02d" % i)
        out, ids = self.search("--use", "dashboard", "--style", "editorial")
        self.assertEqual(len(ids), 5)
        self.assertTrue(all(int(i[-2:]) % 4 == 2 for i in ids), ids)
        self.assertLessEqual(len(out), 2000)
        self.assertLessEqual(len(out.splitlines()), 15)
        for i in ids:
            self.assertIn(os.path.join(self.pc.private, "captures", i), out)
        _, ids = self.search("--mode", "dark", "--limit", "8")
        self.assertEqual(sorted(int(i[-2:]) % 5 for i in ids), [0] * 8)

    def test_AC_4_1_color_names_and_hex_match_palettes_and_captured_pages(self):
        green = dict(fakes.PALETTE, primary="#0a7a3c", accent="#7fe0a8")
        self.pc = fakes.Pc(self.tmp, [entry("colors"), entry("colors", "g", schemes={"light": green}), entry("layouts")])
        self.assertEqual(self.search("--color", "green", kind="colors")[1], ["color-g"])
        self.assertEqual(self.search("--color", "#0046cf", kind="colors")[1], ["color-a"])
        self.assertIn("#0044cc", self.search("--color", "blue", kind="colors")[0])
        self.assertEqual(self.search("--color", "red")[1], [])
        d = fakes.write_images(self.pc.private, "layout-a")
        with open(os.path.join(d, "outline.json"), "w") as f:
            json.dump({"desktop": {"colors": {"background": [["#ffffff", 900], ["#c4161c", 300]]}}}, f)
        self.assertEqual(self.search("--color", "red")[1], ["layout-a"])
        self.assertEqual(self.pc.run("search", "--kind", "colors", "--color", "blurple")[0], 2)

    def test_AC_4_2_the_same_search_again_gives_mostly_others(self):
        for _ in range(5):
            _, first = self.search("--use", "landing")
            _, second = self.search("--use", "landing")
            self.assertLessEqual(len(set(first) & set(second)), 1)

    def test_AC_4_2_results_differ_in_style(self):
        out, ids = self.search("--limit", "4", "--seed", "3")
        self.assertEqual(len({int(i[-2:]) % 4 for i in ids}), 4, ids)

    def test_AC_4_2_results_differ_in_host_and_hue(self):
        same_host = [entry("libraries", "x%d" % n, url="https://one.example.com/%d" % n) for n in range(8)]
        self.pc = fakes.Pc(self.tmp, same_host + [entry("libraries", n) for n in "ab"])
        reds = [entry("colors", "r%d" % n, schemes={"light": dict(fakes.PALETTE, primary="#c4161c")}) for n in range(8)]
        for seed in range(8):
            ids = self.search("--limit", "3", "--seed", str(seed), kind="libraries")[1]
            self.assertLessEqual({"lib-a", "lib-b"}, set(ids))
        self.pc = fakes.Pc(self.tmp, reds + [entry("colors", "blue")])
        for seed in range(8):
            self.assertIn("color-blue", self.search("--limit", "4", "--seed", str(seed), kind="colors")[1])

    def test_AC_4_3_a_picked_entry_ranks_below_equal_unpicked_ones(self):
        twins = [entry("libraries", n) for n in "abcd"]
        self.pc = fakes.Pc(self.tmp, twins)
        self.assertEqual(self.pc.run("pick", "lib-b", "--project", "shop")[0], 0)
        for seed in range(10):
            self.assertEqual(self.search("--seed", str(seed), kind="libraries")[1][-1], "lib-b")
        rc, _, err = self.pc.run("pick", "lib-zz", "--project", "shop")
        self.assertEqual(rc, 2)
        self.assertIn("lib-zz", err)

    def test_AC_4_3_only_the_last_500_uses_are_kept(self):
        for _ in range(6):
            self.assertEqual(self.pc.run("pick", *["layout-%02d" % n for n in range(40)] * 3, "--project", "p")[0], 0)
        with open(os.path.join(self.pc.private, "recent.json")) as f:
            self.assertEqual(len(json.load(f)["picked"]), 500)

    def test_AC_4_3_a_damaged_memory_is_reported_not_a_traceback(self):
        os.makedirs(self.pc.private)
        path = os.path.join(self.pc.private, "recent.json")
        for text in ("[]", "{", "\xff"):
            with open(path, "w", encoding="latin-1") as f:
                f.write(text)
            rc, _, err = self.pc.run("search", "--kind", "layouts")
            self.assertEqual(rc, 1)
            self.assertIn(path, err)

    def test_AC_4_4_a_seed_repeats_the_same_output(self):
        self.search()
        self.assertEqual(self.search("--seed", "1")[0], self.search("--seed", "1")[0])

    def test_AC_4_5_too_few_results_name_the_filter_to_drop(self):
        out, ids = self.search("--use", "dashboard", "--style", "bold")
        self.assertEqual(ids, [])
        self.assertRegex(out, "drop --(use|style)")
        self.assertIn("drop --use --style", self.search("--use", "docs", "--style", "neon")[0])
        self.assertNotIn("drop", self.search("--use", "dashboard")[0])

    def test_AC_4_6_show_prints_the_entry_and_its_images_or_how_to_capture_it(self):
        rc, out, _ = self.pc.run("show", "layout-03")
        self.assertEqual(rc, 0)
        self.assertIn("12 columns", out)
        self.assertIn("not captured", out)
        self.assertIn("opsctl ui-lib capture layout-03", out)
        d = fakes.write_images(self.pc.private, "layout-03")
        out = self.pc.run("show", "layout-03")[1]
        for n in ("desktop", "phone", "desktop-full", "phone-full"):
            self.assertIn(os.path.join(d, n + ".webp"), out)
        self.assertEqual(self.pc.run("show", "nope")[0], 2)


if __name__ == "__main__":
    unittest.main()
