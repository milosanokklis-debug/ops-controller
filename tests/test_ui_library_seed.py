"""The seeded UI reference library: valid, varied, and without any third-party image in git."""
import os
import re
import subprocess
import unittest
from collections import Counter

from opsctl import config
from opsctl.uilib import check, store

FOLDER = "skills/ui-stages/library"


class Seed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entries, _ = store.read_library(store.LIBRARY)

    def of(self, kind):
        return [e for e in self.entries if e["kind"] == kind]

    def test_ac_6_1_the_library_has_no_problems(self):
        self.assertTrue(self.entries)
        nothing = os.path.join(config.HERE, "no-such-folder")
        lines, code = check.run(store.Store({"HOME": nothing}, shared=nothing))
        self.assertEqual((lines[0], code), ("ok", 0), lines)

    def test_ac_6_2_five_entries_of_each_kind(self):
        for kind in store.KINDS:
            with self.subTest(kind=kind):
                self.assertGreaterEqual(len(self.of(kind)), 5)

    def test_ac_6_3_layouts_cover_four_uses_and_a_dashboard_or_app(self):
        uses = {use for e in self.of("layouts") for use in e["uses"]}
        self.assertGreaterEqual(len(uses), 4)
        self.assertTrue(uses & {"dashboard", "app"})

    def test_ac_6_4_palettes_cover_light_and_dark(self):
        schemes = {scheme for e in self.of("colors") for scheme in e["schemes"]}
        self.assertEqual(schemes, {"light", "dark"})

    def test_ac_6_5_git_tracks_only_entries_and_the_format(self):
        tracked = subprocess.run(["git", "ls-files", FOLDER], cwd=config.HERE, capture_output=True, text=True,
                                 check=True).stdout.split()
        self.assertEqual(sorted(tracked),
                         sorted(["%s/FORMAT.md" % FOLDER] + ["%s/%s.jsonl" % (FOLDER, k) for k in store.KINDS]))

    def test_sources_are_allowed(self):
        path = os.path.join(config.HERE, "docs", "ui-library-sources.md")
        self.assertTrue(os.path.isfile(path), "docs/ui-library-sources.md is missing")
        with open(path) as f:
            rows = re.findall(r"^\| ([a-z0-9.-]+\.[a-z]+) \|.*\| (use|no) \| \d{4}-\d\d-\d\d \|$", f.read(), re.M)
        verdict = dict(rows)
        self.assertEqual(len(rows), len(verdict), "a site is listed twice")
        self.assertGreaterEqual(len(verdict), 20)
        self.assertGreaterEqual(list(verdict.values()).count("use"), 8)
        for e in self.entries:
            with self.subTest(id=e["id"]):
                self.assertEqual(verdict.get(check.host(e["found_on"]["url"])), "use", e["found_on"])

    def layouts_for(self, *uses):
        return [e["id"] for e in self.of("layouts") if set(uses) & set(e["uses"])]

    def assert_at_least(self, minimums, count):
        for what, minimum in minimums.items():
            with self.subTest(what=what):
                self.assertGreaterEqual(count(what), minimum)

    def test_layout_minimums_app_side(self):
        self.assertGreaterEqual(len(self.of("layouts")), 80)
        self.assertGreaterEqual(len(self.layouts_for("dashboard", "app")), 30)
        self.assert_at_least({"docs": 15, "settings": 5, "sign-in": 5}, lambda use: len(self.layouts_for(use)))

    def test_layout_minimums_and_spread(self):
        layouts = self.of("layouts")
        self.assertGreaterEqual(len(layouts), 200)
        self.assert_at_least({"homepage": 30, "landing": 30, "portfolio": 20, "shop": 20, "blog": 15, "pricing": 10},
                             lambda use: len(self.layouts_for(use)))
        self.assertLessEqual(sum(e["uses"] == ["landing"] for e in layouts), 60)
        self.assert_at_least({"dark": 50, "light": 80},
                             lambda mode: sum(e["mode"] in (mode, "both") for e in layouts))
        styles = Counter(style for e in layouts for style in e["styles"])
        self.assert_at_least(dict.fromkeys(check.STYLES, 3), styles.__getitem__)
        self.assertLessEqual(max(styles.values()), 0.4 * len(layouts), styles.most_common(1))
        lists = Counter(e["found_on"]["name"] for e in layouts)
        self.assertGreaterEqual(len(lists), 8)
        self.assertLessEqual(max(lists.values()), 0.3 * len(layouts), lists.most_common(1))

    def test_navigation_minimums(self):
        menus = self.of("navigation")
        self.assertGreaterEqual(len(menus), 50)
        self.assertEqual(len({e["pattern"] for e in menus}), len(menus))
        self.assertGreaterEqual(sum(bool({"dashboard", "app", "docs"} & set(e["uses"])) for e in menus), 10)

    def test_color_minimums(self):
        palettes = self.of("colors")
        pages = {check.host(e["url"]) for e in self.of("layouts") + self.of("navigation")}
        paired = sum(check.host(e["url"]) in pages for e in palettes)
        self.assertGreaterEqual(len(palettes), 200)
        self.assertGreaterEqual(paired, 80)
        self.assertGreaterEqual(len(palettes) - paired, 60)
        self.assert_at_least({"dark": 70, "light": 100}, lambda mode: sum(mode in e["schemes"] for e in palettes))
        for e in palettes:
            for mode, ratios in e["contrast"].items():
                for role, ratio in ratios.items():
                    if ratio < 4.5:
                        with self.subTest(id=e["id"], mode=mode, role=role):
                            self.assertIn("contrast", e["borrow"].lower())
                            self.assertRegex(e["borrow"], rf"\b{ratio:.1f}\b")
                            to_fix = e["schemes"][mode]["primary" if role == "on_primary" else role]
                            self.assertNotIn(to_fix, e["borrow"].lower())

    def test_library_and_animation_minimums(self):
        self.assert_at_least({"libraries": 60, "animations": 60}, lambda kind: len(self.of(kind)))
        frameworks = Counter(name for e in self.of("libraries") for name in e["framework"])
        self.assert_at_least(dict.fromkeys(["React", "Vue", "Svelte", "CSS", "Web Components"], 5),
                             frameworks.__getitem__)

    def test_no_note_is_used_twice(self):
        for field in ("why", "borrow"):
            texts = Counter(" ".join(e[field].lower().split()) for e in self.entries)
            with self.subTest(field=field):
                self.assertEqual([text for text, times in texts.items() if times > 1], [])


if __name__ == "__main__":
    unittest.main()
