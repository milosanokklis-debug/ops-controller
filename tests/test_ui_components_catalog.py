"""The components catalog: every Example is tokens only, and the entries come from shadcn/ui and Radix sources."""
import importlib.util
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(ROOT, "skills", "ui-stages", "catalog", "components")
spec = importlib.util.spec_from_file_location("ui_components", os.path.join(ROOT, "scripts", "ui_components.py"))
ui_components = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui_components)


def entries():
    for name in sorted(os.listdir(FOLDER)):
        if name.endswith(".md") and name != "index.md":
            with open(os.path.join(FOLDER, name), encoding="utf-8") as f:
                yield name, f.read()


class ComponentsCatalogTest(unittest.TestCase):
    def test_at_least_40_entries(self):
        self.assertGreaterEqual(len(list(entries())), 40)

    def test_every_example_is_tokens_only(self):
        for name, text in entries():
            example = re.search(r"## Example\n(.*?)\n## ", text, re.S).group(1)
            found = list(ui_components._scan(example))
            self.assertEqual(found, [], "%s: %s" % (name, found))

    def test_at_least_8_entries_name_a_shadcn_or_radix_source(self):
        named = [n for n, t in entries() if re.search(r"\nsource: https://(ui\.shadcn\.com|www\.radix-ui\.com|github\.com/shadcn-ui)/", t)]
        self.assertGreaterEqual(len(named), 8, named)

    def test_every_example_fence_is_a_language_and_every_section_is_prose(self):
        for name, text in entries():
            self.assertRegex(text, r"\n```(tsx|css)\n", name)
            for heading in ("Adapt to another stack", "Anti-patterns", "Check"):
                body = re.search(r"## %s\n(.*?)(\n## |\Z)" % heading, text, re.S).group(1).strip()
                self.assertGreater(len(body.split()), 3, "%s: %s: %r" % (name, heading, body))

    def test_copied_entries_use_a_copy_license(self):
        for name, text in entries():
            if "\ncopied: true\n" in text:
                self.assertRegex(text, r"\nlicense: (MIT|Apache-2\.0)\n", name)


if __name__ == "__main__":
    unittest.main()
