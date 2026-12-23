"""opsctl ui-lib sheet: one static page on this PC that shows the whole library."""
import json
import os
import re
import tempfile
import unittest

from tests import ui_library_fakes as fakes
from tests.ui_library_fakes import entry


class SheetTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def sheet(self, pc, root):
        before = {n: os.stat(os.path.join(pc.library, n)).st_mtime_ns for n in os.listdir(pc.library)}
        rc, out, err = pc.run("sheet")
        self.assertEqual(rc, 0, err)
        path = os.path.join(root, "contact-sheet.html")
        self.assertIn(path, out)
        self.assertEqual({n: os.stat(os.path.join(pc.library, n)).st_mtime_ns for n in os.listdir(pc.library)}, before)
        with open(path, encoding="utf-8") as f:
            return f.read()

    def test_every_git_entry_is_shown_escaped_and_own_sites_are_left_out(self):
        entries = fakes.one_of_each() + [entry("layouts", "shop", uses=["shop"], title="<script>alert(1)</script>",
                                               url='https://layout-shop.example.com/?a=1&b="><b>')]
        pc = fakes.Pc(self.tmp, entries)
        for e in entries:
            if e["kind"] in ("layouts", "navigation"):
                fakes.write_images(pc.private, e["id"])
        own = os.path.join(pc.private, "own", "personal", "my-site")
        os.makedirs(own)
        with open(os.path.join(own, "entry.json"), "w") as f:
            json.dump(entry("layouts", "mine", id="my-site", title="My own site"), f)
        page = self.sheet(pc, pc.private)
        for e in entries:
            self.assertIn('id="%s"' % e["id"], page)
        for i in ("layout-a", "layout-shop", "nav-a"):
            for name in ("desktop", "phone"):
                self.assertRegex(page, r'<img [^>]*loading="lazy"[^>]*src="captures/%s/%s.webp"' % (i, name))
        self.assertNotRegex(page, r"(?i)<script|<b>")
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertNotIn("my-site", page)
        self.assertNotIn("My own site", page)
        self.assertNotRegex(page, r'(?i)src="https?:|<link|<iframe|url\(')
        self.assertLess(page.index("landing (1)"), page.index('id="layout-a"'))
        self.assertLess(page.index("shop (1)"), page.index('id="layout-shop"'))
        for text in (fakes.PALETTE["primary"], "18.9", fakes.WHY, fakes.BORROW):
            self.assertIn(text, page)

    def test_the_sheet_is_in_the_shared_root_and_links_private_images_by_full_path(self):
        pc = fakes.Pc(self.tmp, [entry("layouts"), entry("navigation")])
        os.makedirs(pc.shared)
        fakes.write_images(pc.shared, "layout-a")
        folder = fakes.write_images(pc.private, "nav-a")
        page = self.sheet(pc, pc.shared)
        self.assertIn('src="captures/layout-a/desktop.webp"', page)
        self.assertIn('src="file://%s/phone.webp"' % folder, page)
        self.assertEqual(os.stat(os.path.join(pc.shared, "contact-sheet.html")).st_mode & 0o777, 0o644)

    def test_an_entry_without_a_capture_says_so_and_a_bad_entry_is_refused(self):
        pc = fakes.Pc(self.tmp, [entry("layouts")])
        self.assertRegex(self.sheet(pc, pc.private), re.compile(r'id="layout-a".*not captured', re.S))
        fakes.write_library(pc.library, [entry("colors", schemes={"light": dict(fakes.PALETTE, text="red;}")})])
        rc, _, err = pc.run("sheet")
        self.assertEqual(rc, 1)
        self.assertIn("color-a", err)


if __name__ == "__main__":
    unittest.main()
