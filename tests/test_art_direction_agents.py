"""The shared art-direction how-to and its render tool (skills/ui-stages): they work without the ui-forge files."""
import os
import shutil
import struct
import tempfile
import unittest

from tests.test_ui_forge_tools import NODE, ROOT, chromium, node_major, run_tree, write

STAGES = os.path.join(ROOT, "skills", "ui-stages")


def files(top):
    return [os.path.join(d, n) for d, _, names in os.walk(top) for n in names]


def read(path):
    with open(path) as f:
        return f.read()


class ArtDirectionGuideTest(unittest.TestCase):
    def test_no_ui_stages_file_uses_a_ui_forge_path(self):
        self.assertTrue(os.path.isfile(os.path.join(STAGES, "tools", "render.mjs")))
        for path in files(STAGES):
            # a catalog entry's source: line only credits where the text came from
            used = [n for n in read(path).splitlines() if "ui-forge/" in n and not n.startswith("source: ")]
            self.assertEqual(used, [], path)

    def test_the_guide_is_short_and_names_the_commands(self):
        path = os.path.join(STAGES, "art-direction.md")
        self.assertTrue(os.path.isfile(path))
        text = read(path)
        self.assertLess(len(text.split()), 350)
        for want in ("tools/render.mjs", "--size 1440x900", "opsctl job direction --round", "--option A", "--failed",
                     "Picked direction:"):
            self.assertIn(want, text)


@unittest.skipUnless(node_major() >= 22 and chromium(), "needs node 22+ and Chromium")
class RenderTest(unittest.TestCase):
    def test_the_moved_render_makes_a_1440x900_png_without_ui_forge(self):
        with tempfile.TemporaryDirectory() as tmp:
            alone = os.path.join(tmp, "ui-stages")
            shutil.copytree(STAGES, alone)
            self.assertTrue(os.path.isfile(os.path.join(alone, "tools", "render.mjs")))
            page, png = os.path.join(tmp, "a.html"), os.path.join(tmp, "a.png")
            write(page, "<!doctype html><title>t</title><body style='background:#143'><h1>Stock</h1>\n")
            p = run_tree([NODE, os.path.join(alone, "tools", "render.mjs"), page, png, "--size", "1440x900"], 60, cwd=tmp)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            with open(png, "rb") as f:
                head = f.read(24)
        self.assertEqual(head[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(struct.unpack(">II", head[16:24]), (1440, 900))


if __name__ == "__main__":
    unittest.main()
