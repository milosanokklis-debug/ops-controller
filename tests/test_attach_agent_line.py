"""Each agent the owner reads has one short line: attach a screenshot, do not link to GitHub."""
import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONSOLES = ("lane-console", "project-console")
OTHERS = ("project-planner", "devops", "qualifier")


def read(path):
    with open(path) as f:
        return f.read()


class AttachLineTest(unittest.TestCase):
    def test_each_agent_has_one_attach_line(self):
        bodies = {os.path.basename(p)[:-3]: read(p) for p in glob.glob(os.path.join(ROOT, "agents", "*.md"))}
        builders = {n for n, body in bodies.items() if "<!-- shared:hub-adapter:start -->" in body}
        self.assertIn("builder", builders)
        for name in (*CONSOLES, *OTHERS, *builders):
            with self.subTest(name):
                command = "opsctl console attach" if name in CONSOLES else "opsctl job attach"
                lines = [x for x in bodies[name].splitlines() if re.search(r"opsctl (console|job) attach\b", x)]
                self.assertEqual(len(lines), 1, lines)
                self.assertIn("`%s " % command, lines[0])
                self.assertRegex(lines[0], r"(?i)screenshot the owner should see")
                self.assertIn("instead of linking to GitHub", lines[0])
                self.assertLessEqual(len(lines[0].split()), 30)


class FrontmatterTest(unittest.TestCase):
    def test_1ff85a05_no_plain_value_holds_a_colon_and_a_space(self):
        """YAML reads `a: b: c` as an error, so such a value needs quotes."""
        for path in glob.glob(os.path.join(ROOT, "agents", "*.md")):
            text = read(path)
            if not text.startswith("---\n"):
                continue
            for line in text.split("---\n")[1].splitlines():
                value = re.sub(r"^[\w-]+:\s*", "", line)
                with self.subTest(os.path.basename(path), line=line[:60]):
                    self.assertFalse(value[:1] not in "\"'[{" and ": " in value)


if __name__ == "__main__":
    unittest.main()
