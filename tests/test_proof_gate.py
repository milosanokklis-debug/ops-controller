"""The proof gate: `opsctl job done`, `qa-request`, `finish` and `proof check` hold until every handoff step,
Done-when item and the simplicity check has a proof at the PR head."""
import os
import unittest
from unittest import mock

from opsctl import handoff, proof
from tests.fakes import tmpdir
from tests.test_gate import HEAD, OTHER, PR, GateCase

HANDOFF = """# Three steps

## Steps
1. **One**
   Check: a test.
   Proof: `python3 -m unittest tests.test_one`
2. **Two**
   Check: a test.
   Proof: `python3 -m unittest tests.test_two`
3. **Three**
   Check: a test.
   Proof: `python3 -m unittest tests.test_three`

## Done when
- [ ] one works (proof: `python3 -m unittest tests.test_one`)
- [ ] two works (proof: `python3 -m unittest tests.test_two`)

## Risks
- none
"""
OLD_HANDOFF = HANDOFF.replace("   Proof:", "   Note:")


def p(step, kind, sha=HEAD, exit_code=0, repo="me/app", link=None):
    return {"step": step, "kind": kind, "sha": sha, "exit_code": exit_code, "repo": repo, "link": link,
            "command": "python3 -m unittest", "excerpt": "OK"}


def full(sha=HEAD, steps=(1, 2, 3), repo="me/app"):
    out = []
    for i in steps:
        out += [p(str(i), "test-red", sha="0" * 40, exit_code=1, repo=repo), p(str(i), "test-green", sha=sha, repo=repo)]
    return out + [p("done:1", "test-green", sha, repo=repo), p("done:2", "ci", sha, repo=repo),
                  p("simplicity", "simplicity", sha, repo=repo)]


class MissingTest(unittest.TestCase):
    job = {"agent": "ops-builder", "handoff": HANDOFF}
    heads = {"me/app": HEAD}

    def test_handoff_counts_steps_and_done_items(self):
        self.assertEqual((handoff.steps(HANDOFF), handoff.done_items(HANDOFF)), (3, 2))

    def test_complete_set_is_clear(self):
        self.assertEqual(proof.missing(self.job, full(), self.heads), [])

    def test_a_record_only_step_needs_no_red_or_green_run(self):
        job = dict(self.job, handoff=HANDOFF.replace("2. **Two**\n", "2. **Two**\n   Files: none (hub record only)\n"))
        proofs = [x for x in full() if x["step"] != "2"]
        self.assertEqual(proof.missing(job, proofs + [p("2", "command")], self.heads), [])
        self.assertEqual(proof.missing(job, proofs, self.heads), ["step 2: no passing proof"])

    def test_a_none_expected_step_with_a_pathless_note_is_record_only(self):
        for files in ("none expected; a fix goes in the files of steps 1 and 2", "none expected", "none; see above."):
            self.assertEqual(handoff.record_only("## Steps\n1. **One**\n   Files: %s\n" % files), {1}, files)
        for files in ("none expected; a fix goes in `a.py`", "none expected; else a.py", "none; then src/x",
                      "none expected, then a", "none expected; README.md"):
            self.assertEqual(handoff.record_only("## Steps\n1. **One**\n   Files: %s\n" % files), set(), files)

    def test_a_step_that_names_a_file_still_needs_red_and_green(self):
        for files in ("Files: `a.py`", "Files: none yet, then `a.py`", "Files: none\n   Files: `a.py`"):
            job = dict(self.job, handoff=HANDOFF.replace("2. **Two**\n", "2. **Two**\n   %s\n" % files))
            proofs = [x for x in full() if x["step"] != "2"] + [p("2", "command")]
            self.assertEqual(len(proof.missing(job, proofs, self.heads)), 2, files)

    def test_missing_step_is_named(self):
        why = proof.missing(self.job, full(steps=(1, 3)), self.heads)
        self.assertTrue(any("step 2" in w for w in why), why)
        self.assertFalse(any("step 1" in w or "step 3" in w for w in why), why)

    def test_old_sha_is_stale(self):
        ps = [x for x in full() if x["step"] != "2"] + [p("2", "test-red", exit_code=1), p("2", "test-green", OTHER)]
        why = proof.missing(self.job, ps, self.heads)
        self.assertTrue(any("step 2" in w and "stale" in w for w in why), why)

    def test_a_failing_green_run_does_not_count(self):
        ps = [x for x in full() if not (x["step"] == "3" and x["kind"] == "test-green")] + [p("3", "test-green", exit_code=1)]
        self.assertTrue(any("step 3" in w for w in proof.missing(self.job, ps, self.heads)))

    def test_a_step_needs_a_green_test_not_just_any_passing_proof(self):
        ps = [x for x in full() if not (x["step"] == "2" and x["kind"] == "test-green")] + [p("2", "lint")]
        why = proof.missing(self.job, ps, self.heads)
        self.assertTrue(any("step 2" in w for w in why), why)

    def test_a_light_builder_with_proof_lines_may_not_merge_by_hand(self):
        from opsctl import agents
        from tests.test_agents import SID

        def deny(h):
            j = dict(self.job, mode="light", handoff=h, lane="personal", id="j1")
            argv = agents.command("builder", j, cwd="/w", session_id=SID, env={}, qa=False).argv
            return argv[argv.index("--disallowedTools") + 1:]
        self.assertIn(agents.MERGE_DENY[0], deny(HANDOFF))
        self.assertNotIn(agents.MERGE_DENY[0], deny(OLD_HANDOFF))

    def test_missing_test_red_is_reported(self):
        ps = [x for x in full() if not (x["step"] == "1" and x["kind"] == "test-red")]
        why = proof.missing(self.job, ps, self.heads)
        self.assertTrue(any("step 1" in w and "test-red" in w for w in why), why)

    def test_missing_done_item_and_simplicity_are_reported(self):
        ps = [x for x in full() if x["step"] not in ("done:2", "simplicity")]
        why = " | ".join(proof.missing(self.job, ps, self.heads))
        self.assertIn("done:2", why)
        self.assertIn("simplicity", why)

    def test_ui_jobs_need_a_screenshot(self):
        job = dict(self.job, agent="ui-layout")
        self.assertTrue(any("screenshot" in w for w in proof.missing(job, full(), self.heads)))
        self.assertEqual(proof.missing(job, full() + [p("3", "screenshot", exit_code=None, link="/tmp/a.png")],
                                       self.heads), [])

    def test_multi_repo_proof_must_match_its_own_repo_head(self):
        heads = {"me/app": HEAD, "me/api": OTHER}
        ps = [x for x in full() if x["step"] != "2"] + [p("2", "test-red", exit_code=1, repo="me/api"),
                                                         p("2", "test-green", sha=HEAD, repo="me/api")]
        why = proof.missing(self.job, ps, heads)
        self.assertTrue(any("step 2" in w and "stale" in w for w in why), why)

    def test_local_builder_needs_no_sha_and_no_test_red(self):
        job = dict(self.job, agent="local-builder")
        ps = [p(s, "command", sha=None, repo=None) for s in ("1", "2", "3", "done:1", "done:2")]
        self.assertEqual(proof.missing(job, ps + [p("simplicity", "simplicity", sha=None, repo=None)], None), [])
        self.assertTrue(any("step 3" in w for w in proof.missing(job, ps[:2] + ps[3:], None)))

    def test_only_handoffs_with_proof_lines_are_gated(self):
        self.assertTrue(proof.enforced({"handoff": HANDOFF}))
        self.assertFalse(proof.enforced({"handoff": OLD_HANDOFF}))
        self.assertFalse(proof.enforced({"handoff": None}))


class GateDoneTest(GateCase):
    """A light personal-lane job (QA Kevin off) in review with its PR at HEAD, green and open."""

    def setUp(self):
        super().setUp()
        home = tmpdir()
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {"HOME": home.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.building()
        self.w.jobs[self.jid].update(agent="ops-builder", handoff=HANDOFF, mode="light")
        self.assertEqual(self.run_("builder", "review", "--pr", PR)[0], 0)

    def proofs(self, ps):
        self.w.proofs += [dict(x, job_id=self.jid) for x in ps]

    def test_done_with_a_step_missing_its_proof_exits_1_naming_it(self):
        self.proofs(full(steps=(1, 3)))
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 1, out)
        self.assertIn("step 2", out)
        self.assertEqual(self.merges, [])
        self.assertEqual(self.w.jobs[self.jid]["state"], "review")

    def test_done_with_a_stale_proof_names_the_step(self):
        self.proofs(full(sha=OTHER))
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 1, out)
        self.assertIn("stale", out)

    def test_done_with_every_proof_merges(self):
        self.proofs(full())
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.merges), 1)
        self.assertEqual(self.w.jobs[self.jid]["state"], "done")

    def test_a_hub_without_proof_routes_holds_the_merge(self):
        self.proofs(full())
        self.w.proof_routes = False
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 1, out)
        self.assertIn("v3.78", out)
        self.assertEqual(self.merges, [])

    def test_a_job_without_proof_lines_keeps_todays_gates(self):
        self.w.jobs[self.jid]["handoff"] = OLD_HANDOFF
        self.prs[PR]["state"] = "MERGED"
        rc, out = self.run_("builder", "done", "--pr", PR)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "done")

    def test_proof_check_prints_what_is_missing(self):
        self.proofs(full(steps=(1, 3)))
        rc, out = self.run_("builder", "proof", "check")
        self.assertEqual(rc, 1, out)
        self.assertIn("step 2", out)
        self.proofs(full(steps=(2,))[:2])
        rc, out = self.run_("builder", "proof", "check")
        self.assertEqual(rc, 0, out)


class GateQaRequestTest(GateCase):
    def test_qa_request_refuses_while_proofs_are_missing(self):
        home = tmpdir()
        self.addCleanup(home.cleanup)
        patch = mock.patch.dict(os.environ, {"HOME": home.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.w.jobs[self.jid]["lane"] = "work"
        self.hub = self.w.device("d-work", "work")
        self.prs[PR]["draft"] = True
        self.building()
        self.w.jobs[self.jid].update(agent="ops-builder", handoff=HANDOFF)
        self.assertEqual(self.run_("builder", "review", "--pr", PR)[0], 0)
        results = os.path.join(self.sd, "results.md")
        with open(results, "w") as f:
            f.write("OK\n")
        out = self.refused("builder", "qa-request", "--pr", PR, "--sha", HEAD, "--results-file", results)
        self.assertIn("step 1", out)
        self.w.proofs += [dict(x, job_id=self.jid) for x in full()]
        rc, out = self.run_("builder", "qa-request", "--pr", PR, "--sha", HEAD, "--results-file", results)
        self.assertEqual(rc, 0, out)


class GateFinishTest(GateCase):
    def report(self):
        path = os.path.join(self.sd, "report.md")
        with open(path, "w") as f:
            f.write("# Report\nDid it.")
        return path

    def test_local_builder_finish_needs_every_step_proven_with_no_sha(self):
        self.building()
        self.w.jobs[self.jid].update(agent="local-builder", mode="light", handoff=HANDOFF)
        ps = [p(s, "command", sha=None, repo=None) for s in ("1", "2", "3", "done:1", "done:2", "simplicity")]
        self.w.proofs += [dict(x, job_id=self.jid) for x in ps[1:]]
        out = self.refused("builder", "finish", "--report-file", self.report())
        self.assertIn("step 1", out)
        self.w.proofs.append(dict(ps[0], job_id=self.jid))
        rc, out = self.run_("builder", "finish", "--report-file", self.report())
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.jid]["state"], "done")
