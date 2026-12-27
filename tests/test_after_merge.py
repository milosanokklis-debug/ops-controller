"""Steps and Done-when items a handoff marks `(after merge)`: parsed and sent by `qualify`, skipped by the gate before
the merge, and holding `done` until they are proven after it (hub v3.101)."""
import os
import unittest
from unittest import mock

from opsctl import agents, handoff, jobcli
from tests.test_audit_cli import Case as AuditCase
from tests.test_console_cli import Case as ConsoleCase
from tests.test_gate import OTHER, PR, PR2
from tests.test_jobcli import EST, GOOD_HANDOFF, Case
from tests.test_proof_gate import HANDOFF, OLD_HANDOFF, full, p
from tests.test_qa_request import QaCase

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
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


class GateTest(QaCase):
    """A personal light job in review, its draft PR green at HEAD; step 3 and done:2 are proven after the merge."""

    def setUp(self):
        super().setUp()
        self.lane("personal")
        self.building()
        self.w.jobs[self.jid].update(agent="ops-builder", handoff=HANDOFF, mode="light", after_merge=["3", "done:2"])
        self.assertEqual(self.run_("builder", "review", "--pr", PR)[0], 0)

    def prove(self, *proofs):
        self.w.proofs += [dict(x, job_id=self.jid) for x in proofs]

    def before(self):
        """Every proof but those of the marked items."""
        self.prove(*[x for x in full(steps=(1, 2)) if x["step"] != "done:2"])

    def after(self):
        self.prove(p("3", "command", sha=OTHER), p("done:2", "screenshot", sha=None, exit_code=None, link="https://x.example/s.png"))

    def merged(self):
        self.prs[PR]["state"] = "MERGED"

    def state(self):
        return self.w.jobs[self.jid]["state"]

    def test_f25e64b8_qa_request_passes_with_only_the_other_items_proven(self):
        self.settings(qa_kevin=True)
        self.before()
        rc, out = self.request()
        self.assertEqual(rc, 0, out)

    def test_f25e64b8_an_unproven_unmarked_item_still_holds(self):
        self.settings(qa_kevin=True)
        self.prove(*[x for x in full(steps=(1,)) if x["step"] != "done:2"])
        rc, out = self.request()
        self.assertEqual(rc, 2, out)
        self.assertIn("step 2", out)
        self.assertNotIn("step 3", out)
        self.settings()
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual((rc, self.merges), (1, []), out)

    def test_f25e64b8_done_merges_then_waits_for_the_marked_items(self):
        self.before()
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 1, out)
        self.assertEqual(len(self.merges), 1)
        self.assertIn("step 3", out)
        self.assertIn("done:2", out)
        self.assertEqual(self.state(), "review")
        self.assertNotIn("complete", [c[0] for c in self.hub.calls])
        self.after()
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual((len(self.merges), self.state()), (1, "done"))

    def test_f25e64b8_a_failing_or_red_proof_does_not_prove_a_marked_item(self):
        self.before()
        self.prove(p("3", "test-red"), p("3", "command", exit_code=1), p("done:2", "rerun"))
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 1, out)
        self.assertIn("step 3", out)
        self.assertIn("done:2", out)

    def test_f25e64b8_items_the_owner_marked_hold_a_job_without_proof_lines(self):
        self.w.jobs[self.jid]["handoff"] = OLD_HANDOFF
        self.merged()
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 1, out)
        self.assertIn("step 3", out)
        self.assertEqual(self.run_("builder", "proof", "check")[0], 1)

    def test_f25e64b8_proof_check_lists_marked_items_apart_before_the_merge(self):
        self.before()
        rc, out = self.run_("builder", "proof", "check")
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"(?m)^after merge: step 3\b")
        self.assertRegex(out, r"(?m)^after merge: done:2\b")
        self.assertNotIn("missing", out)
        self.merged()
        rc, out = self.run_("builder", "proof", "check")
        self.assertEqual(rc, 1, out)
        self.assertRegex(out, r"(?m)^missing: .*step 3\b")
        self.assertNotIn("after merge: step", out)
        self.after()
        rc, out = self.run_("builder", "proof", "check")
        self.assertEqual(rc, 0, out)

    def test_f25e64b8_a_proof_of_a_marked_item_is_refused_while_a_pr_is_open(self):
        ran = os.path.join(self.sd, "ran")
        for step in ("3", "done:2"):
            out = self.refused("builder", "proof", "run", "--step", step, "--kind", "command", "--", "touch", ran)
            self.assertIn(PR, out)
            self.refused("builder", "proof", "add", "--step", step, "--kind", "screenshot", "--link", "https://x.example/s.png")
        self.assertFalse(os.path.exists(ran))
        self.assertEqual(self.run_("builder", "proof", "run", "--step", "2", "--kind", "command", "--", "true")[0], 0)
        self.merged()
        rc, out = self.run_("builder", "proof", "run", "--step", "3", "--kind", "command", "--", "touch", ran)
        self.assertEqual(rc, 0, out)
        self.assertTrue(os.path.exists(ran))

    def test_f25e64b8_a_proof_of_a_marked_item_is_refused_without_a_pr_or_when_gh_fails(self):
        self.merged()
        view = self.prs.pop(PR)
        self.assertIn(PR, self.refused("builder", "proof", "run", "--step", "3", "--kind", "command", "--", "true"))
        self.prs[PR] = view
        self.w.jobs[self.jid].update(pr_url=None, pr_urls=None)
        self.w.progress.clear()
        self.assertIn("no PR", self.refused("builder", "proof", "run", "--step", "3", "--kind", "command", "--", "true"))

    def test_f25e64b8_a_job_whose_prs_were_all_dropped_ends_without_the_marked_items(self):
        self.w.jobs[self.jid].update(related_repos=["me/api"], pr_urls=[PR, PR2])
        self.prs[PR2] = {"state": "CLOSED", "head": OTHER, "checks": "SUCCESS"}
        self.prs[PR]["state"] = "CLOSED"
        for pr in (PR, PR2):
            self.hub.progress(self.jid, agents.dropped_entry(pr, "not needed"))
            self.hub.settle_pr(self.jid, pr, "dropped", "not needed")
        with mock.patch.object(jobcli, "_branch_prs", return_value=[]):
            self.assertEqual(self.run_("builder", "proof", "run", "--step", "3", "--kind", "command", "--", "true")[0], 0)
            self.w.proofs.clear()
            rc, out = self.run_("builder", "done", "--pr", PR, "--pr", PR2)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.state(), "done")


class ConsoleTest(ConsoleCase):
    def test_f25e64b8_the_console_posts_the_items_and_the_reason(self):
        rc, _ = self.run_cli("after-merge", "j1", "--items", "3, done:2", "--reason", "needs the live timer")
        self.assertEqual(rc, 0)
        self.assertEqual(self.hub.calls[-1][1:], ("POST", "/console/jobs/j1/after-merge",
                                                 {"items": ["3", "done:2"], "reason": "needs the live timer"}))

    def test_f25e64b8_empty_items_clear_the_list(self):
        rc, _ = self.run_cli("after-merge", "j1", "--items", "", "--reason", "provable before the merge")
        self.assertEqual(rc, 0)
        self.assertEqual(self.hub.calls[-1][3]["items"], [])

    def test_f25e64b8_items_and_reason_are_required(self):
        for argv in (("--items", "3"), ("--reason", "x")):
            rc, _ = self.run_cli("after-merge", "j1", *argv)
            self.assertNotEqual(rc, 0)
        self.assertEqual(self.hub.calls, [])

    def test_f25e64b8_an_older_hub_without_the_route_is_named(self):
        self.hub.replies.append((404, {"error": "not_found", "detail": None}))
        rc, out = self.run_cli("after-merge", "j1", "--items", "3", "--reason", "x")
        self.assertEqual(rc, 1)
        self.assertIn("update the hub", out)


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as f:
        return " ".join(f.read().split())


class RulesTest(unittest.TestCase):
    def test_f25e64b8_a_blocked_merge_is_a_devops_flag_only_when_it_stays_blocked(self):
        for path in ("agents/shared/hub-builder.md", "agents/builder.md"):
            self.assertIn("--watch`; still blocked: devops flag;", read(path), path)

    def test_f25e64b8_the_template_and_both_qualifiers_show_the_marker_and_the_rule(self):
        for path in ("docs/handoff-template.md", "agents/qualifier.md", "agents/project-qualifier.md"):
            self.assertIn("- [ ] (after merge) <", read(path), path)
        for path in ("agents/qualifier.md", "agents/project-qualifier.md"):
            self.assertIn("Opening the PR, merging and routine deploys are never steps", read(path), path)
            self.assertIn("provable only after the merge starts with `(after merge)` and comes last", read(path), path)

    def carriers(self):
        """The agent files with the shared Builder rules."""
        found = [p for p in ("agents/" + f for f in os.listdir(os.path.join(ROOT, "agents")) if f.endswith(".md")) if "shared:hub-adapter:start" in read(p)]
        self.assertGreater(len(found), 5)
        return found

    def test_f25e64b8_every_builder_proves_the_marked_items_after_the_merge(self):
        for path in self.carriers():
            self.assertRegex(read(path), r"`\(after merge\)` items: prove them after the merge, then `opsctl job done` again")

    def test_880184bb_every_builder_knows_that_the_update_pass_deploys_ops_hub(self):
        for path in self.carriers():
            rule = " ".join(read(path).split("- `(after merge)` items:")[1].split("<!-- shared:hub-adapter:end")[0].split())
            for words in ("With `hub_deploy` on, the update pass deploys ops-hub", "the listener resumes you", "devops flag, never an owner step"):
                self.assertIn(words, rule, path)

    def test_f25e64b8_qa_kevin_and_the_lane_console_know_the_marker(self):
        qa = read("agents/qa-kevin.md")
        self.assertIn("An `after merge:` line is no gap", qa)
        self.assertIn("provable before the merge is a finding", qa)
        self.assertRegex(read("agents/lane-console.md"), r"`after-merge <id> --items [^`]*--reason [^`]*`[^-]*owner turns only")
