"""opsctl ui-lib capture and root: resumable captures, the size limits, and the shared and private roots."""
import fcntl
import os
import stat
import tempfile
import unittest
from unittest import mock

from opsctl.uilib import capture
from tests import ui_library_fakes as fakes
from tests.ui_library_fakes import entry

SITES = [entry("layouts", n) for n in "abc"]


class Tool:
    """Stands in for capture.mjs: writes the files, or answers what `answers` says for a URL."""

    def __init__(self, **answers):
        self.answers, self.urls = answers, []

    def __call__(self, url, folder):
        self.urls.append(url)
        answer = self.answers.get(url.split("//")[1].split(".")[0].replace("-", "_"), ("ok", None))
        if answer[0] != "ok":
            if answer[0] == "broken":
                from opsctl.uilib import store
                raise store.LibraryError("the tool failed")
            if answer[0] == "killed":
                os.makedirs(folder, exist_ok=True)
                open(os.path.join(folder, "desktop.webp"), "wb").close()
                raise KeyboardInterrupt
            return answer
        os.makedirs(folder, exist_ok=True)
        for n in ("desktop", "phone", "desktop-full", "phone-full"):
            with open(os.path.join(folder, n + ".webp"), "wb") as f:
                f.write(fakes.webp())
        with open(os.path.join(folder, "outline.json"), "w") as f:
            f.write("{}")
        return "ok", None


class StoreCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        floor = mock.patch.object(capture, "MIN_FREE", 0)
        floor.start()
        self.addCleanup(floor.stop)
        self.pc = fakes.Pc(tmp.name, SITES)
        self.captures = os.path.join(self.pc.private, "captures")

    def mode(self, *path):
        return stat.S_IMODE(os.stat(os.path.join(*path)).st_mode)

    def capture(self, *argv, tool=None):
        tool = tool or Tool()
        rc, out, err = self.pc.run("capture", *argv, capture_page=tool)
        return rc, out + err, [u.split("layout-")[1][0] for u in tool.urls]


class CaptureTest(StoreCase):
    def test_37f61636_captures_ignore_the_hosts_free_disk(self):
        full = mock.Mock(free=6 * 10**9)
        with mock.patch("shutil.disk_usage", return_value=full):
            rc, out, _ = self.capture("layout-a")
        self.assertEqual(rc, 0, out)

    def test_AC_3_1_a_killed_run_resumes_with_the_unfinished_entries_only(self):
        with self.assertRaises(KeyboardInterrupt):
            self.capture("--missing", tool=Tool(layout_b=("killed", None)))
        self.assertEqual(os.listdir(self.captures), ["layout-a"])
        rc, out, urls = self.capture("--missing")
        self.assertEqual((rc, urls), (0, ["b", "c"]), out)
        self.assertEqual(sorted(os.listdir(self.captures)), ["layout-a", "layout-b", "layout-c"])
        self.assertEqual(self.capture("--missing")[2], [])
        self.assertEqual(self.capture("layout-a")[2], [])

    def test_AC_3_1_limit_and_named_entries(self):
        self.assertEqual(self.capture("--missing", "--limit", "2")[2], ["a", "b"])
        self.assertEqual(self.capture("layout-c")[2], ["c"])
        rc, out, _ = self.capture("layout-zz")
        self.assertEqual(rc, 2)
        self.assertIn("layout-zz", out)
        self.assertEqual(self.capture()[0], 2)

    def test_AC_3_1_a_failed_page_is_tried_twice_and_again_only_with_retry(self):
        bad = {"layout_b": ("blocked", "bot check")}
        rc, out, urls = self.capture("--missing", tool=Tool(**bad))
        self.assertEqual((rc, urls), (1, ["a", "b", "c"]))
        self.assertRegex(out, "layout-b: blocked: bot check")
        self.assertEqual(self.capture("--missing", tool=Tool(**bad))[2], ["b"])
        self.assertEqual(self.capture("--missing", tool=Tool(**bad))[2], [])
        self.assertEqual(self.capture("--missing", "--retry")[::2], (0, ["b"]))

    def test_AC_3_1_a_page_that_breaks_the_tool_does_not_stop_the_others(self):
        broken = {"layout_a": ("broken", None)}
        rc, out, urls = self.capture("--missing", tool=Tool(**broken))
        self.assertEqual((rc, urls), (1, ["a", "b", "c"]), out)
        self.assertIn("layout-a: failed: the tool failed", out)
        self.assertEqual(self.capture("--missing", tool=Tool(**broken))[2], ["a"])
        self.assertEqual(self.capture("--missing")[2], [])

    def test_AC_3_1_entries_given_up_on_are_named_with_the_way_to_retry(self):
        broken = {"layout_a": ("broken", None)}
        for _ in range(2):
            self.capture("--missing", tool=Tool(**broken))
        for argv in (("--missing",), ("layout-a",)):
            rc, out, urls = self.capture(*argv)
            self.assertEqual((rc, urls), (1, []))
            self.assertRegex(out, "layout-a: skipped.*the tool failed.*--retry")
        self.assertEqual(self.capture("layout-a", "--retry")[::2], (0, ["a"]))

    def test_AC_3_1_an_id_given_twice_is_captured_once(self):
        self.assertEqual(self.capture("layout-a", "layout-a")[::2], (0, ["a"]))

    def test_AC_3_1_a_limit_below_one_is_a_usage_error(self):
        for argv in (("capture", "--missing", "--limit", "-1"), ("search", "--kind", "layouts", "--limit", "0")):
            with self.assertRaises(SystemExit) as e, mock.patch("sys.stderr"):
                self.pc.run(*argv)
            self.assertEqual(e.exception.code, 2)

    def test_AC_3_1_only_one_capture_runs_at_a_time(self):
        os.makedirs(self.pc.private)
        with open(os.path.join(self.pc.private, "capture.lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            rc, out, urls = self.capture("--missing")
        self.assertEqual((rc, urls), (1, []))
        self.assertIn("another", out)

    def test_AC_3_2_the_size_cap_and_the_disk_floor_stop_with_exit_3_and_delete_nothing(self):
        self.capture("layout-a")
        with mock.patch.object(capture, "MAX_BYTES", 100):
            rc, out, urls = self.capture("--missing")
        self.assertEqual((rc, urls), (3, []))
        self.assertIn("full", out)
        with mock.patch.object(capture, "MIN_FREE", 1 << 60):
            rc, out, urls = self.capture("--missing")
        self.assertEqual((rc, urls), (3, []))
        self.assertIn("free", out)
        self.assertEqual(os.listdir(self.captures), ["layout-a"])

    def test_AC_3_2_the_cap_counts_both_roots(self):
        self.capture("layout-a")
        os.makedirs(self.pc.shared)
        with mock.patch.object(capture, "MAX_BYTES", capture.ENTRY_BYTES + 100):
            self.assertEqual(self.capture("--missing")[0], 3)

    def test_AC_3_2_private_captures_are_readable_by_this_user_only(self):
        self.capture("layout-a")
        self.assertEqual(self.mode(self.pc.private), 0o700)
        self.assertEqual(self.mode(self.captures, "layout-a", "desktop.webp"), 0o600)


class SharedTest(StoreCase):
    def test_AC_3_3_a_read_only_shared_root_is_read_and_new_captures_are_private(self):
        fakes.write_images(self.pc.shared, "layout-a")
        with mock.patch("os.access", lambda path, mode, **kw: not path.startswith(self.pc.shared) or mode == os.R_OK):
            rc, out, urls = self.capture("--missing")
        self.assertEqual((rc, urls), (0, ["b", "c"]), out)
        self.assertEqual(os.listdir(os.path.join(self.pc.shared, "captures")), ["layout-a"])
        self.assertEqual(sorted(os.listdir(self.captures)), ["layout-b", "layout-c"])
        self.assertEqual(self.pc.run("check", "--media")[0], 0)

    def test_AC_3_3_a_writable_shared_root_gets_captures_every_user_can_read(self):
        os.makedirs(self.pc.shared)
        old = os.umask(0o077)
        self.addCleanup(os.umask, old)
        self.capture("layout-a")
        d = os.path.join(self.pc.shared, "captures")
        self.assertEqual((self.mode(d), self.mode(d, "layout-a"), self.mode(d, "layout-a", "phone.webp")), (0o755, 0o755, 0o644))
        self.assertFalse(os.path.exists(self.captures))

    def test_AC_3_4_root_names_the_owner_step_while_the_shared_root_is_missing(self):
        self.capture("layout-a")
        rc, out, _ = self.pc.run("root")
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"sudo install -d -o \S+ -g \S+ -m 0755 %s" % self.pc.shared)
        self.assertIn(self.pc.private, out)
        rc, out, err = self.pc.run("root", "--share")
        self.assertEqual(rc, 1)
        self.assertIn("sudo install", out + err)

    def test_AC_3_4_share_copies_third_party_captures_and_never_the_owners_sites(self):
        self.capture("--missing")
        fakes.write_images(self.pc.private, "not-in-the-library")
        own = os.path.join(self.pc.private, "own", "my-site")
        os.makedirs(own)
        with open(os.path.join(own, "desktop.webp"), "wb") as f:
            f.write(fakes.webp())
        os.makedirs(self.pc.shared)
        rc, out, _ = self.pc.run("root", "--share")
        self.assertEqual(rc, 0, out)
        self.assertEqual(sorted(os.listdir(self.pc.shared)), ["captures"])
        shared = os.path.join(self.pc.shared, "captures")
        self.assertEqual(sorted(os.listdir(shared)), ["layout-a", "layout-b", "layout-c"])
        self.assertEqual(self.mode(shared, "layout-b", "desktop.webp"), 0o644)
        self.assertNotIn("sudo", out)
        self.assertEqual(self.pc.run("root", "--share")[0], 0)


if __name__ == "__main__":
    unittest.main()
