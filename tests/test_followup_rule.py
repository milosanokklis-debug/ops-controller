"""Builders file what they do not fix as GitHub issues and link them in the PR; the PR body alone is never the record."""
import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEV_LOOP = "plugins/kit-code/skills/dev-loop/SKILL.md"
PRINCIPLES = "plugins/kit-code/skills/code-principles/SKILL.md"
KIT_BUILD = "plugins/kit-core/skills/build/SKILL.md"
SHARED = ("agents/shared/hub-builder.md",) + tuple("agents/%s.md" % n for n in (
    "builder", "agent-maker", "agent-researcher", "ui-builder", "ui-forge", "ui-tokens", "ui-components", "ui-layout",
    "ui-state", "ui-qa"))


def flat(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return " ".join(f.read().split())


def between(text, start, end):
    return text.split(start, 1)[1].split(end, 1)[0]


class DevLoopTest(unittest.TestCase):
    def setUp(self):
        self.text = flat(DEV_LOOP)

    def test_the_report_table_has_a_followup_row_for_both_adapters(self):
        row = between(self.text, "| `REPORT followup", "| `REPORT")
        for need in ("gh issue create", "agent-finding", "opsctl job followup"):
            self.assertIn(need, row)

    def test_the_rule_names_the_fields_the_private_route_and_the_pr_links(self):
        rule = between(self.text, "Follow-ups:", "## Scripts")
        for need in ("path:line", "what goes wrong and when", "proof", "suggested fix", "source", "security",
                     "tell only the user", "public", "links", "`Closes #<n>`", "existing open issue"):
            self.assertIn(need, rule)

    def test_step_4b_and_the_triage_file_what_stays_unfixed(self):
        self.assertIn("REPORT followup", between(self.text, "4b. **Improve.**", "5. **Self-clean"))
        triage = between(self.text, "2. **Triage.**", "3. Record the review gate")
        self.assertIn("REPORT followup", triage)
        self.assertIn("major", triage.split("REPORT followup")[0])
        self.assertIn("inor", triage.split("REPORT followup")[0])


class TextsTest(unittest.TestCase):
    def test_rule_14_and_the_kit_build_skill_point_to_it(self):
        self.assertIn("REPORT followup", between(flat(PRINCIPLES), "14. **Leave", "## Comments"))
        self.assertIn("REPORT followup", between(flat(KIT_BUILD), "3. Fix every blocker", "4. Review gate"))

    def test_every_hub_builder_has_the_command_and_its_limits(self):
        for path in SHARED:
            adapter = between(flat(path), "`REPORT followup", "- Raising the mode")
            for need in ("opsctl job followup --kind", "--fingerprint", "--at <path:line>", "--problem", "--fix",
                         "--proof-file", "--pr <url>", "unsure", "`--kind security`", "Closes #<n>"):
                self.assertIn(need, adapter, path)

    def test_the_pr_body_is_changed_with_a_call_that_works_on_gh_2_46(self):
        for path in SHARED:
            with self.subTest(path=path):
                self.assertNotIn("gh pr edit", flat(path))
                self.assertIn("gh api -X PATCH repos/<owner/name>/pulls/<n> -F body=@<file>", flat(path))

    def test_the_local_builder_files_too(self):
        self.assertIn("opsctl job followup --kind", between(flat("agents/local-builder.md"), "## Hub adapter", "## Critical"))

    def test_registrations_in_another_repo_are_filed(self):
        for path in ("agents/agent-maker.md", "skills/make-agent/SKILL.md"):
            own = flat(path).split("<!-- shared:hub-adapter:start -->")[0]
            self.assertIn("opsctl job followup", own, path)

    def test_no_text_leaves_a_follow_up_as_a_mere_line(self):
        for pattern in ("agents/**/*.md", "skills/**/*.md*", "plugins/kit-*/**/*.md"):
            for path in glob.glob(os.path.join(ROOT, pattern), recursive=True):
                self.assertIsNone(re.search(r"follow-up lines? in the PR|minors in Decisions and the PR body", flat(path)),
                                  path)


if __name__ == "__main__":
    unittest.main()
