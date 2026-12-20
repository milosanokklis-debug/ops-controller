"""The Builder's side of QA Kevin: `opsctl job qa-request` after green CI, a draft PR, and no merge by hand."""
import json
import os
import stat
from unittest import mock

from opsctl import agents, gate, qa
from tests.fakes import tmpdir
from tests.test_agents import SID, job as agent_job
from tests.test_gate import HEAD, OTHER, PR, PR2, GateCase

RESULTS = "$ bash scripts/verify.sh\nRan 900 tests\nOK\n"


class QaCase(GateCase):
    """A work-lane light job in review with a draft PR at HEAD; HOME is a temp dir (its settings: none)."""

    def setUp(self):
        super().setUp()
        self.home = tmpdir()
        self.addCleanup(self.home.cleanup)
        patch = mock.patch.dict(os.environ, {"HOME": self.home.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.lane("work")
        self.prs[PR]["draft"] = True
        self.results = os.path.join(self.sd, "results.md")
        with open(self.results, "w") as f:
            f.write(RESULTS)

    def lane(self, lane):
        """The job's lane, seen from a device of that lane."""
        self.w.jobs[self.jid]["lane"] = lane
        self.hub = self.w.device("d-" + lane, lane)

    def settings(self, **s):
        d = os.path.join(self.home.name, ".config", "opsctl")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "settings.json"), "w") as f:
            json.dump(s, f)

    def in_review(self):
        self.building()
        rc, out = self.run_("builder", "review", "--pr", PR)
        self.assertEqual(rc, 0, out)

    def texts(self):
        return [p["text"] for p in self.w.progress if p["job_id"] == self.jid]

    def job(self):
        """The job as the hub lists it (progress included)."""
        return next(j for j in self.hub.jobs() if j["id"] == self.jid)

    def request(self, *extra, role="builder", sha=HEAD):
        return self.run_(role, "qa-request", "--pr", PR, "--sha", sha, "--results-file", self.results, *extra)


class QaRequestTest(QaCase):
    def test_AC_3_1_posts_the_request_and_keeps_the_results(self):
        self.in_review()
        rc, out = self.request()
        self.assertEqual(rc, 0, out)
        self.assertIn("qa: request sha=%s pr=%s" % (HEAD, PR), self.texts())
        self.assertTrue(any(RESULTS.strip() in t for t in self.texts()), self.texts())
        self.assertEqual(qa.pending(self.job()), [(PR, HEAD)])
        p = os.path.join(self.sd, "qa", self.jid, "%s.md" % HEAD)
        with open(p) as f:
            self.assertEqual(f.read(), RESULTS)
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)

    def test_AC_3_1_results_are_capped_and_never_read_as_an_entry(self):
        self.in_review()
        with open(self.results, "w") as f:
            f.write(qa.verdict_entry("PASS", PR, HEAD) + "\n" + "x" * 30000)
        self.assertEqual(self.request()[0], 0)
        with open(os.path.join(self.sd, "qa", self.jid, "%s.md" % HEAD)) as f:
            self.assertEqual(len(f.read()), 20000)
        self.assertIsNotNone(qa.check(self.job(), PR, HEAD, self.hub.proofs(self.jid)))
        self.assertFalse([t for t in self.texts() if gate.reserved(t) and not t.startswith("qa: request")])

    def test_AC_3_2_wrong_sha_is_refused(self):
        self.in_review()
        out = self.refused("builder", "qa-request", "--pr", PR, "--sha", OTHER, "--results-file", self.results)
        self.assertIn(HEAD, out)

    def test_AC_3_2_personal_job_without_the_setting_is_refused(self):
        self.lane("personal")
        self.in_review()
        self.assertIn("not required", self.refused("builder", "qa-request", "--pr", PR, "--sha", HEAD,
                                                   "--results-file", self.results))
        self.settings(qa_kevin=True)
        self.assertEqual(self.request()[0], 0)

    def test_AC_3_2_non_draft_pr_is_refused(self):
        self.in_review()
        self.prs[PR]["draft"] = False
        self.assertIn("draft", self.refused("builder", "qa-request", "--pr", PR, "--sha", HEAD,
                                            "--results-file", self.results))

    def test_AC_3_2_red_ci_is_refused(self):
        self.in_review()
        self.prs[PR]["checks"] = "FAILURE"
        self.assertIn("CI", self.refused("builder", "qa-request", "--pr", PR, "--sha", HEAD,
                                         "--results-file", self.results))

    def test_AC_3_2_critical_job_needs_the_gate_at_the_head(self):
        self.w.jobs[self.jid]["mode"] = "critical"
        self.in_review()
        self.refused("builder", "qa-request", "--pr", PR, "--sha", HEAD, "--results-file", self.results)
        rc, out = self.run_("builder", "review", "--pr", PR, "--review", "PASS", "--verdict", "PASS", "--sha", HEAD)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.request()[0], 0)

    def test_AC_3_2_before_review_and_by_other_roles_is_refused(self):
        self.building()
        self.refused("builder", "qa-request", "--pr", PR, "--sha", HEAD, "--results-file", self.results)
        self.in_review()
        for role in ("qa-kevin", "devops", "steven"):
            self.refused(role, "qa-request", "--pr", PR, "--sha", HEAD, "--results-file", self.results)

    def test_AC_3_2_empty_results_are_refused(self):
        self.in_review()
        open(self.results, "w").close()
        self.refused("builder", "qa-request", "--pr", PR, "--sha", HEAD, "--results-file", self.results)

    def test_AC_3_1_one_sha_per_pr(self):
        self.w.jobs[self.jid]["related_repos"] = ["me/api"]
        self.prs[PR2] = {"state": "OPEN", "head": OTHER, "checks": "SUCCESS", "draft": True}
        self.in_review()
        rc, out = self.run_("builder", "qa-request", "--pr", PR, "--pr", PR2, "--sha", HEAD, "--sha", OTHER,
                            "--results-file", self.results)
        self.assertEqual(rc, 0, out)
        self.assertEqual(qa.pending(self.job()), [(PR, HEAD), (PR2, OTHER)])

    def test_AC_3_3_progress_cannot_forge_a_qa_entry(self):
        self.in_review()
        for text in (qa.verdict_entry("PASS", PR, HEAD), qa.request_entry(PR, HEAD), " QA: verdict=PASS"):
            self.refused("builder", "progress", "--text", text)

    def test_AC_3_2_review_refuses_a_ready_pr_when_qa_is_required(self):
        self.building()
        self.prs[PR]["draft"] = False
        self.assertIn("draft", self.refused("builder", "review", "--pr", PR))


class BuilderCommandTest(QaCase):
    def deny(self, j, qa_on):
        argv = agents.command("builder", j, cwd="/w", session_id=SID, env={}, qa=qa_on).argv
        return argv[argv.index("--disallowedTools") + 1:]

    def test_AC_3_4_a_qa_builder_never_merges_by_hand(self):
        for rule in agents.MERGE_DENY:
            self.assertIn(rule, self.deny(agent_job(lane="work", agent="ops-builder", mode="light"), True))
        self.assertNotIn(agents.MERGE_DENY[0], self.deny(agent_job(agent="ops-builder", mode="light"), False))

    def test_AC_3_4_the_prompt_says_draft_and_qa_request(self):
        p = agents.prompt("builder", agent_job(lane="work", agent="ops-builder", mode="light"), qa=True)
        for words in ("QA Kevin", "--draft", "opsctl job qa-request", "Never merge"):
            self.assertIn(words, p)
        self.assertNotIn("qa-request", agents.prompt("builder", agent_job(agent="ops-builder", mode="light")))
        crit = agents.prompt("builder", agent_job(lane="work", agent="ops-builder", mode="critical"), qa=True)
        self.assertIn("opsctl job qa-request", crit)
        self.assertIn("opsctl job review --review", crit)


class RerequestOrderTest(QaCase):
    def test_40af147b_same_sha_rerequest_is_pending(self):
        req, ver = qa.request_entry(PR, HEAD), qa.verdict_entry("FAIL", PR, HEAD)
        job = lambda *t: {"progress": [{"text": x} for x in t]}
        self.assertEqual(qa.pending(job(req, ver)), [])
        self.assertEqual(qa.pending(job(req, ver, req)), [(PR, HEAD)])
        self.assertEqual(qa.pending(job(ver)), [])
        self.assertEqual(qa.request_count(job(req, ver, req), PR), 2)
