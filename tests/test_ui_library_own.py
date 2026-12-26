"""opsctl ui-lib add-own: the owner's own sites, and a work site that only the work lane sees."""
import json
import os
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

from opsctl.uilib import capture
from tests import ui_library_fakes as fakes
from tests.test_ui_library_store import Tool
from tests.ui_library_fakes import entry

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PNG = b"\x89PNG\r\n\x1a\n" + b"x" * 50


class OwnTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        floor = mock.patch.object(capture, "MIN_FREE", 0)
        floor.start()
        self.addCleanup(floor.stop)
        self.pc = fakes.Pc(self.tmp, [entry("layouts", "lib")], lane="work")

    def add(self, *argv, tool=None, **over):
        path = os.path.join(self.tmp, "entry.json")
        with open(path, "w") as f:
            json.dump(entry("layouts", "mine", **over), f)
        rc, out, err = self.pc.run("add-own", "--file", path, *argv, capture_page=tool or Tool())
        return rc, out + err

    def sees(self, lane, pc=None):
        pc = pc or self.pc
        pc.set_lane(lane)
        rc, out, err = pc.run("search", "--kind", "layouts", "--seed", "1")
        self.assertEqual(rc, 0, err)
        found = "layout-mine" in out
        self.assertEqual(pc.run("show", "layout-mine")[0], 0 if found else 2)
        self.assertEqual("layouts: 2" in pc.run("check")[1], found)
        return found

    def modes(self, folder):
        """{path below folder: mode} for the folder and all it holds."""
        return {os.path.relpath(p, folder): stat.S_IMODE(os.stat(p).st_mode)
                for d, _, files in os.walk(folder) for p in [d] + [os.path.join(d, f) for f in files]}

    def test_AC_5_1_a_work_site_is_private_and_only_the_work_lane_sees_it(self):
        os.makedirs(self.pc.shared)
        before = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout
        library = {n: os.path.getsize(os.path.join(self.pc.library, n)) for n in os.listdir(self.pc.library)}
        old = os.umask(0)
        self.addCleanup(os.umask, old)
        rc, out = self.add()
        self.assertEqual(rc, 0, out)
        own = os.path.join(self.pc.private, "own")
        modes = self.modes(own)
        self.assertIn("work/layout-mine/desktop.webp", modes)
        for path, mode in modes.items():
            self.assertEqual(mode, 0o600 if "." in os.path.basename(path)[1:] else 0o700, path)
        self.assertEqual(stat.S_IMODE(os.stat(self.pc.private).st_mode), 0o700)
        self.assertEqual(os.listdir(self.pc.shared), [])
        self.assertTrue(self.sees("work"))
        for lane in ("personal", "hub", None):
            self.assertFalse(self.sees(lane), lane)
        self.assertEqual({n: os.path.getsize(os.path.join(self.pc.library, n)) for n in os.listdir(self.pc.library)}, library)
        self.assertEqual(subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True).stdout, before)

    def test_an_own_site_may_repeat_a_navigation_pattern(self):
        pc = fakes.Pc(os.path.join(self.tmp, "nav"), [entry("navigation", "lib", pattern="side-rail")], lane="work")
        path = os.path.join(self.tmp, "nav.json")
        with open(path, "w") as f:
            json.dump(entry("navigation", "mine", pattern="side-rail"), f)
        rc, out, err = pc.run("add-own", "--file", path, capture_page=Tool())
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(pc.run("check")[0], 0)

    def test_AC_5_1_another_lane_cannot_tell_that_a_work_site_exists(self):
        self.assertEqual(self.add()[0], 0)
        with open(os.path.join(self.pc.private, "own", "work", "layout-mine", "entry.json"), "w") as f:
            f.write("{broken")
        self.assertEqual(self.pc.run("search", "--kind", "layouts")[0], 1)
        self.assertFalse(self.sees("personal"))
        self.assertEqual(self.add()[0], 0, "the id of a hidden site was refused")

    def test_AC_5_2_shared_is_refused_on_the_work_lane_and_with_no_lane(self):
        os.makedirs(self.pc.shared)
        for lane in ("work", None):
            self.pc.set_lane(lane)
            tool = Tool()
            rc, out = self.add("--shared", tool=tool)
            self.assertEqual((rc, tool.urls), (2, []), out)
            self.assertIn("lane", out)
            self.assertEqual(os.listdir(self.pc.shared), [])
            self.assertFalse(os.path.exists(os.path.join(self.pc.private, "own")))

    def test_AC_5_3_a_personal_site_shared_is_found_by_the_work_lane_of_another_user(self):
        os.makedirs(self.pc.shared)
        self.pc.set_lane("personal")
        rc, out = self.add("--shared")
        self.assertEqual(rc, 0, out)
        other = fakes.Pc(os.path.join(self.tmp, "other"), [entry("layouts", "lib")], lane="work")
        other.shared = self.pc.shared
        self.assertTrue(self.sees("work", other))
        self.assertEqual(self.modes(os.path.join(self.pc.shared, "own"))["personal/layout-mine/entry.json"], 0o644)

    def test_AC_5_3_a_personal_site_is_private_to_its_user_by_default(self):
        os.makedirs(self.pc.shared)
        self.pc.set_lane("personal")
        self.assertEqual(self.add()[0], 0)
        self.assertEqual(os.listdir(self.pc.shared), [])
        self.assertTrue(self.sees("hub"))

    def test_AC_5_4_given_screenshots_are_copied_for_a_site_behind_a_login(self):
        shots = [os.path.join(self.tmp, n) for n in ("d.png", "p.png")]
        for s in shots:
            with open(s, "wb") as f:
                f.write(PNG)
        tool = Tool()
        rc, out = self.add("--images", *shots, tool=tool)
        self.assertEqual((rc, tool.urls), (0, []), out)
        self.assertEqual(sorted(os.listdir(os.path.join(self.pc.private, "own", "work", "layout-mine"))),
                         ["desktop.png", "entry.json", "phone.png"])
        out = self.pc.run("check", "--media")[1]
        self.assertNotIn("layout-mine:", out)
        self.assertIn("desktop.png", self.pc.run("show", "layout-mine")[1])
        with open(shots[0], "wb") as f:
            f.write(b"<html>")
        rc, out = self.add("--images", *shots, id="layout-mine2", url="https://mine2.example.com/")
        self.assertEqual(rc, 2)
        self.assertIn("d.png", out)

    def test_AC_5_5_a_bad_duplicate_or_unreachable_site_stores_nothing(self):
        for over, word in (({"why": "Nice."}, "why"), ({"url": "https://layout-lib.example.com/x"}, "host"),
                           ({"id": "layout-lib"}, "id")):
            tool = Tool()
            rc, out = self.add(tool=tool, **over)
            self.assertEqual((rc, tool.urls), (2, []), out)
            self.assertIn(word, out)
        rc, out = self.add(styles=["\x1b]0;x\x07"], **{"\x1b[31m": 1})
        self.assertEqual(rc, 2)
        self.assertNotIn("\x1b", out)
        rc, out = self.add(tool=Tool(layout_mine=("blocked", "bot check")))
        self.assertEqual(rc, 1)
        self.assertIn("bot check", out)
        self.assertFalse(self.sees("work"))
        self.assertEqual(self.add()[0], 0)
        self.assertEqual(self.add()[0], 2, "the same id twice")


if __name__ == "__main__":
    unittest.main()
