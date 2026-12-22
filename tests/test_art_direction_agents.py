"""The shared art-direction how-to and its render tool (skills/ui-stages): they work without the ui-forge files."""
import os
import shutil
import struct
import tempfile
import unittest

from tests.test_ui_stages_tools import NODE, ROOT, chromium, node_major, run_tree, write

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


class AgentPointerTest(unittest.TestCase):
    STAGE_AGENTS = ("ui-tokens", "ui-components", "ui-layout", "ui-state", "ui-qa")

    def agent(self, name):
        return " ".join(read(os.path.join(ROOT, "agents", name + ".md")).split())

    def test_every_agent_that_asks_names_the_guide(self):
        for name in ("qualifier", "project-qualifier", "project-planner") + self.STAGE_AGENTS:
            self.assertIn("~/.claude/skills/ui-stages/art-direction.md", self.agent(name), name)
        self.assertIn("(art-direction.md)", read(os.path.join(STAGES, "SKILL.md")))

    def test_a_stage_agent_asks_the_owner_only_when_the_handoff_has_no_pick(self):
        for name in self.STAGE_AGENTS:
            text = self.agent(name)
            self.assertNotIn("you never ask the owner anything", text, name)
            self.assertNotIn("Never ask the owner. ", text, name)
            self.assertIn("no `Picked direction:`", text, name)

    def test_ui_forge_asks_with_an_image_per_option(self):
        text = self.agent("ui-forge")
        self.assertIn("--option A <work>/frames/r<n>/", text)
        self.assertNotIn("issue: <comment url>", text)

    def test_an_answer_to_the_image_helpmee_repeats_the_round(self):
        for path in ("skills/ui-stages/art-direction.md", "agents/ui-forge.md"):
            text = " ".join(read(os.path.join(ROOT, path)).split())
            self.assertIn("An answer to a `HELPMEE (art direction images)` is no feedback: ask the same round again", text,
                          path)

    def test_a_builder_records_the_pick_in_the_design_ledger(self):
        self.assertIn("design/STAGES.md", read(os.path.join(STAGES, "art-direction.md")))


class OwnerDocsTest(unittest.TestCase):
    def test_the_owner_guide_shows_the_images_in_the_question(self):
        text = " ".join(read(os.path.join(ROOT, "docs", "owner-steps.md")).split())
        self.assertNotIn("in a comment on the job's GitHub issue", text)
        for want in ("The images are in the question", "HELPMEE (art direction images)", '"Job attachments"'):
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
