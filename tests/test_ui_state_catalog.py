"""The state catalog: every Example is tokens only, and the entries come from the state sources."""
import importlib.util
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(ROOT, "skills", "ui-stages", "catalog", "state")
HOSTS = ("react.dev", "tanstack.com", "react-hook-form.com", "zod.dev", "nextjs.org", "developer.mozilla.org",
         "www.w3.org", "ui.shadcn.com", "html.spec.whatwg.org")
HEADINGS = ("## When to use", "## Example", "## Adapt to another stack", "## Anti-patterns", "## Check")
spec = importlib.util.spec_from_file_location("ui_components", os.path.join(ROOT, "scripts", "ui_components.py"))
ui_components = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ui_components)


def entries():
    for name in sorted(os.listdir(FOLDER)):
        if name.endswith(".md") and name != "index.md":
            with open(os.path.join(FOLDER, name), encoding="utf-8") as f:
                yield name, f.read()


class StateCatalogTest(unittest.TestCase):
    def test_at_least_25_entries(self):
        self.assertGreaterEqual(len(list(entries())), 25)

    def test_sections_are_in_order(self):
        for name, text in entries():
            at = [text.index("\n" + h + "\n") for h in HEADINGS]
            self.assertEqual(at, sorted(at), name)

    def test_every_source_is_on_an_allowed_host(self):
        for name, text in entries():
            self.assertRegex(text, r"\nsource: https://(%s)/\S+\n" % "|".join(map(re.escape, HOSTS)), name)

    def test_every_example_is_tokens_only(self):
        for name, text in entries():
            example = re.search(r"## Example\n(.*?)\n## ", text, re.S).group(1)
            found = list(ui_components._scan(example))
            self.assertEqual(found, [], "%s: %s" % (name, found))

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

    def test_topics_are_covered(self):
        ids = [n[:-3] for n, _ in entries()]
        for topic in ("server-component-fetch", "server-action", "tanstack-query", "optimistic", "react-hook-form", "zod",
                      "url-search-params", "loading", "skeleton", "empty", "error", "pagination", "polling", "sse",
                      "error-boundary"):
            self.assertTrue(any(topic in i for i in ids), topic)


    def test_index_lists_every_entry_once(self):
        with open(os.path.join(FOLDER, "index.md"), encoding="utf-8") as f:
            listed = re.findall(r"^- \[([a-z0-9-]+)\]\(\1\.md\):", f.read(), re.M)
        self.assertEqual(sorted(listed), [n[:-3] for n, _ in entries()])


if __name__ == "__main__":
    unittest.main()
