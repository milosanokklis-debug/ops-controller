"""Steps and Done-when items a handoff marks `(after merge)`: parsed and sent by `qualify`, skipped by the gate before
the merge, and holding `done` until they are proven after it (hub v3.101)."""
import os
import unittest

from opsctl import handoff
from tests.test_audit_cli import Case as AuditCase
from tests.test_jobcli import EST, GOOD_HANDOFF, Case

THIRD = """3. **(after merge) Pull once from prod**
   Files: none
   Check: the first pull prints a new file.
   Proof: `make pull`

## Done when"""


def marked(text=GOOD_HANDOFF):
    """The handoff with a marked third step and a marked second Done-when item."""
    return text.replace("## Done when", THIRD).replace("- [ ] report.md", "- [ ] (after merge) report.md")


def titled(title, text=GOOD_HANDOFF):
    return text.replace("2. **Remove them**", "2. **%s**" % title)


def item(words, text=GOOD_HANDOFF):
    return text.replace("- [ ] report.md lists the space freed.", "- [ ] %s" % words)


class ParseTest(unittest.TestCase):
    def test_f25e64b8_marked_items_are_listed_by_position(self):
        self.assertEqual(handoff.after_merge(marked()), ["3", "done:2"])
        self.assertEqual(handoff.problems(marked()), [])
        self.assertEqual(handoff.after_merge(GOOD_HANDOFF), [])
        self.assertEqual(handoff.after_merge(None), [])

    def test_f25e64b8_the_marker_counts_only_at_the_start_of_a_title_or_item(self):
        self.assertEqual(handoff.after_merge(titled("Remove them", GOOD_HANDOFF.replace(
            "   Check: `du -sh` prints", "   Check: (after merge) `du -sh` prints"))), [])
        self.assertEqual(handoff.after_merge(titled("(after merge) Remove them").replace("2. **(", "2. (").replace(
            "them**", "them")), ["2"])

    def test_f25e64b8_an_unmarked_item_that_happens_after_the_merge_is_named(self):
        for words in ("Pull once after the merge", "Check prod after the deploy", "Pull once merged",
                      "Run the post-merge check", "Open the PR, deploy, and pull once", "Pull once (after merge)",
                      "Pull once\n   after the merge"):
            for text, name in ((titled(words), "step 2"), (item(words), "done:2")):
                found = [p for p in handoff.problems(text) if name in p]
                self.assertEqual(len(found), 1, (words, handoff.problems(text)))
                self.assertIn("(after merge)", found[0])

    def test_f25e64b8_titles_that_only_mention_a_merge_or_deploy_pass(self):
        for words in ("Fix the merge webhook", "Retry after the merge webhook fails", "Add a deploy script",
                      "Log a line after the deploy script runs", "Hold the merge until proofs exist",
                      "Print `after the merge` in the note"):
            for text in (titled(words), item(words)):
                self.assertEqual(handoff.problems(text), [], words)

    def test_f25e64b8_an_unmarked_step_after_a_marked_one_is_a_problem(self):
        bad = handoff.problems(marked().replace("2. **Remove", "2. **(after merge) Remove").replace("3. **(after merge) ", "3. **"))
        self.assertEqual(len(bad), 1, bad)
        self.assertIn("step 3", bad[0])
        self.assertIn("last", bad[0])

    def test_f25e64b8_a_handoff_with_only_marked_steps_is_a_problem(self):
        bad = handoff.problems(marked().replace("1. **", "1. **(after merge) ").replace("2. **", "2. **(after merge) "))
        self.assertEqual(len(bad), 1, bad)
        self.assertIn("every step", bad[0])


class QualifyTest(Case):
    def qualify(self, text, agent="ops-builder", *extra):
        self.qualifying()
        path = os.path.join(self.sd, "h.md")
        with open(path, "w") as f:
            f.write(text)
        return self.run_("qualifier", "qualify", "--handoff-file", path, "--brief", "b", "--tier", "sonnet",
                         "--agent", agent, "--mode", "light", "--reasoning", "r", *EST, *extra)

    def test_f25e64b8_qualify_sends_the_marked_items(self):
        rc, out = self.qualify(marked())
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["after_merge"], ["3", "done:2"])

    def test_f25e64b8_qualify_without_a_marker_sends_no_field(self):
        self.w.after_merge = False
        rc, out = self.qualify(GOOD_HANDOFF)
        self.assertEqual(rc, 0, out)
        self.assertIsNone(self.w.qualify_after_merge)

    def test_f25e64b8_qualify_refuses_a_marker_for_a_local_builder(self):
        rc, out = self.qualify(marked(), "local-builder")
        self.assertEqual(rc, 2, out)
        self.assertIn("(after merge)", out)
        self.assertNotIn("qualify", [c[0] for c in self.hub.calls])

    def test_f25e64b8_an_older_hub_is_named_and_the_marker_is_never_dropped(self):
        self.w.after_merge = False
        self.w.multi_repo = True
        rc, out = self.qualify(marked(), "ops-builder", "--related", "me/api")
        self.assertEqual(rc, 2, out)
        self.assertIn("update the hub", out)
        self.assertEqual([c[0] for c in self.hub.calls].count("qualify"), 1)
        self.assertEqual(self.w.jobs[self.jid]["state"], "qualifying")


class SpawnFixTest(AuditCase):
    def test_f25e64b8_spawn_fix_refuses_a_marker(self):
        self.finding()
        path = self.handoff(marked())
        rc, out = self.run_("auditor", "spawn-fix", "--finding", self.w.findings[0]["id"], "--handoff-file", path,
                            "--agent", "ops-builder", "--tier", "sonnet", "--mode", "light", "--title", "T")
        self.assertEqual(rc, 2, out)
        self.assertIn("(after merge)", out)
        self.assertEqual(self.w.fix_bodies, [])
