"""`opsctl project`: the doc and sections calls of the agent's own job's project, guarded by role and project_role."""
import io
import json
import os
import unittest

from tests.fakes import tmpdir
from tests.memhub3 import World

try:
    from opsctl import projectcli
except ImportError:
    projectcli = None


EST = ("--estimate", "L", "--estimate-reason", "like the last two")


class ProjectCli(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(projectcli, "opsctl.projectcli is missing")
        self.tmp = tmpdir()
        self.w = World()
        self.pid = self.w.create_project("work", "Big", ["o/main"], doc="v1", doc_version=1)
        self.other = self.w.create_project("work", "Other", ["o/main"], doc="other", doc_version=4)
        self.hub = self.w.device("d1", "work")
        job = lambda role, **kw: self.w.create_job("work", "o/main", role, "p", project_id=self.pid, project_role=role, **kw)
        self.plan, self.section, self.change = job("plan"), job("section", section_key="a"), job("change")
        self.plain = self.w.create_job("work", "o/main", "plain", "p")

    def tearDown(self):
        self.tmp.cleanup()

    def run_(self, role, job, *argv):
        env = {k: v for k, v in (("OPSCTL_ROLE", role), ("OPSCTL_JOB_ID", job)) if v}
        out = io.StringIO()
        return projectcli.main(list(argv), env=env, hub=self.hub, out=out), out.getvalue()

    def file(self, text):
        f = os.path.join(self.tmp.name, "in-%d" % len(os.listdir(self.tmp.name)))
        with open(f, "w") as fh:
            fh.write(text)
        return f

    def doc(self):
        return self.w.projects[self.pid]["doc"]

    def test_builder_on_a_change_job_shows_and_logs_notes_only(self):
        rc, out = self.run_("builder", self.change, "show")
        self.assertEqual(rc, 0, out)
        rc, out = self.run_("builder", self.change, "change", "--kind", "note", "--text", "https://docs.test/x")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.projects[self.pid]["changes"][-1]["text"], "https://docs.test/x")
        rc, _ = self.run_("builder", self.change, "put-doc", "--file", self.file("x"), "--base-version", "1")
        self.assertEqual(rc, 2)
        self.assertEqual(self.doc(), "v1")

    def test_qualifier_on_a_section_job_may_not_write_the_doc(self):
        rc, out = self.run_("qualifier", self.section, "put-doc", "--file", self.file("new"), "--base-version", "1")
        self.assertEqual(rc, 2, out)
        self.assertIn("refused", out)
        self.assertEqual(self.doc(), "v1")
        rc, _ = self.run_("qualifier", self.change, "put-sections", "--file", self.file("[]"))
        self.assertEqual(rc, 2)

    def test_qualifier_on_a_plan_job_writes_its_own_projects_doc_and_sections(self):
        rc, out = self.run_("qualifier", self.plan, "put-doc", "--file", self.file("# Plan"), "--base-version", "1",
                            "--note", "draft")
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.doc(), self.w.projects[self.pid]["doc_version"]), ("# Plan", 2))
        self.assertEqual(self.w.projects[self.other]["doc"], "other")
        secs = [{"key": "a", "title": "A", "summary": "do a", "repo": "o/main", "priority": 2}]
        rc, out = self.run_("qualifier", self.plan, "put-sections", "--file", self.file(json.dumps(secs)), *EST)
        self.assertEqual(rc, 0, out)
        self.assertEqual([s["key"] for s in self.w.projects[self.pid]["sections"]], ["a"])

    def test_a_new_section_needs_a_priority_and_a_stored_one_keeps_its_own(self):
        put = lambda *secs: self.run_("qualifier", self.plan, "put-sections", "--file", self.file(json.dumps(secs)), *EST)
        a, b = ({"key": k, "title": k, "summary": "do " + k, "repo": "o/main"} for k in "ab")
        for bad in (a, dict(a, priority=4), dict(a, priority="1")):
            rc, out = put(bad)
            self.assertEqual((rc, self.w.projects[self.pid]["sections"]), (2, []), out)
            self.assertIn("section a", out)
            self.assertIn("0 critical", out)
        self.assertEqual(put(dict(a, priority=1))[0], 0)
        self.assertEqual(put(dict(a, summary="more"), dict(b, priority=3))[0], 0)
        self.assertEqual([(s["summary"], s["priority"]) for s in self.w.projects[self.pid]["sections"]], [("more", 1), ("do b", 3)])

    def test_manager_new_job_without_a_priority_prints_the_rule_and_starts_nothing(self):
        before = len(self.w.jobs)
        rc, out = self.run_("manager", self.plan, "new-job", "--fault", "f", "--title", "t", "--prompt-file", self.file("p"))
        self.assertEqual((rc, len(self.w.jobs)), (2, before))
        self.assertIn("0 critical", out)

    def test_put_sections_requires_the_whole_projects_estimate_and_sends_it(self):
        secs = json.dumps([{"key": "a", "title": "A", "summary": "do a", "repo": "o/main", "priority": 2}])
        for extra in ((), ("--estimate", "M"), ("--estimate-reason", "x"), ("--estimate", "XXL", "--estimate-reason", "x")):
            rc, out = self.run_("qualifier", self.plan, "put-sections", "--file", self.file(secs), *extra)
            self.assertEqual(rc, 2, (extra, out))
            self.assertEqual(self.w.projects[self.pid]["sections"], [], extra)
        rc, out = self.run_("qualifier", self.plan, "put-sections", "--file", self.file(secs), "--estimate", "XL",
                            "--estimate-reason", "like  a and b", "--estimate-basis", "a,b", "--estimate-low-confidence")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.jobs[self.plan]["estimate"],
                         {"bucket": "XL", "reason": "like a and b", "basis_job_ids": ["a", "b"], "low_confidence": True})

    def test_put_sections_on_an_old_hub_retries_without_the_estimate_with_a_note(self):
        self.w.estimates = False
        secs = json.dumps([{"key": "a", "title": "A", "summary": "do a", "repo": "o/main", "priority": 2}])
        rc, out = self.run_("qualifier", self.plan, "put-sections", "--file", self.file(secs), *EST)
        self.assertEqual(rc, 0, out)
        self.assertIn("does not take the estimate", out)
        self.assertEqual([s["key"] for s in self.w.projects[self.pid]["sections"]], ["a"])
        self.assertEqual([c[0] for c in self.hub.calls].count("put_project_sections"), 2)

    def test_reads(self):
        rc, out = self.run_("qualifier", self.section, "doc")
        self.assertEqual((rc, out), (0, "v1"))
        rc, out = self.run_("qualifier", self.section, "show")
        self.assertEqual(rc, 0)
        shown = json.loads(out)
        self.assertEqual((shown["id"], shown["doc_version"]), (self.pid, 1))
        self.assertNotIn("doc", shown)

    def test_stale_base_version_is_a_hub_error(self):
        rc, out = self.run_("scribe", self.section, "put-doc", "--file", self.file("x"), "--base-version", "0")
        self.assertEqual(rc, 1)
        self.assertIn("version_conflict", out)

    def test_scribe_writes_the_doc_and_posts_a_change_for_its_job(self):
        rc, _ = self.run_("scribe", self.section, "put-doc", "--file", self.file("v2"), "--base-version", "1")
        self.assertEqual(rc, 0)
        rc, out = self.run_("scribe", self.section, "change", "--kind", "job", "--text", "merged", "--section-key", "a")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.projects[self.pid]["changes"][-1],
                         {"kind": "job", "text": "merged", "job_id": self.section, "section_key": "a"})
        self.assertEqual(self.run_("scribe", self.section, "put-sections", "--file", self.file("[]"))[0], 2)

    def sections(self, *specs):
        self.w.projects[self.pid]["sections"] = [{"key": k, "title": k, "summary": k, "repo": "o/main", "depends_on": d,
                                                  "job_id": None} for k, d in specs]

    def test_planner_marks_sections_to_start_together(self):
        self.sections(("a", []), ("b", []), ("c", ["a"]))
        rc, out = self.run_("qualifier", self.plan, "start-sections", "--key", "a", "--key", "b")
        self.assertEqual(rc, 0, out)
        self.assertIn(("start_project_sections", self.pid, ["a", "b"]), self.hub.calls)
        self.assertEqual([bool(s.get("start_requested_at")) for s in self.w.projects[self.pid]["sections"]], [True, True, False])
        self.assertIn("a b", out)

    def test_start_sections_on_an_active_project_names_the_sections_the_hub_started_at_once(self):
        self.sections(("a", []), ("b", []))
        self.w.projects[self.pid]["state"] = "active"
        rc, out = self.run_("qualifier", self.plan, "start-sections", "--key", "a", "--key", "b")
        self.assertEqual(rc, 0, out)
        self.assertIn("a b", out)

    def test_start_sections_is_refused_off_the_plan_job_or_without_a_key(self):
        self.sections(("a", []))
        for role, job, argv in (("qualifier", self.section, ["--key", "a"]), ("scribe", self.plan, ["--key", "a"]),
                                ("qualifier", self.change, ["--key", "a"]), ("qualifier", self.plan, [])):
            rc, out = self.run_(role, job, "start-sections", *argv)
            self.assertEqual(rc, 2, (role, argv, out))
        self.assertNotIn("start_project_sections", [c[0] for c in self.hub.calls])

    def test_start_sections_on_an_old_hub_says_the_hub_is_too_old(self):
        self.sections(("a", []))
        self.w.section_start = False
        rc, out = self.run_("qualifier", self.plan, "start-sections", "--key", "a")
        self.assertEqual(rc, 2, out)
        self.assertIn("hub too old for start-sections", out)

    def test_start_sections_of_a_blocked_or_unknown_key_is_a_hub_error(self):
        self.sections(("a", []), ("c", ["a"]))
        for key in ("c", "zz"):
            rc, out = self.run_("qualifier", self.plan, "start-sections", "--key", key)
            self.assertEqual(rc, 1, (key, out))
        self.assertFalse(any(s.get("start_requested_at") for s in self.w.projects[self.pid]["sections"]))

    def test_other_roles_jobs_and_ids_are_refused(self):
        for role, job, argv in (("builder", self.section, ["show"]), ("qualifier", self.plain, ["show"]),
                                ("scribe", self.plain, ["doc"]), (None, self.plan, ["show"]), ("qualifier", None, ["show"]),
                                ("qualifier", self.plan, ["show", self.other]), ("qualifier", self.plan, ["change", "--kind", "job", "--text", "x"])):
            rc, out = self.run_(role, job, *argv)
            self.assertEqual(rc, 2, (role, job, argv, out))


    # ---- the project manager (OPSCTL_ROLE=manager on the plan job)
    def failed_section(self, key, tries):
        jid = self.w.create_job("work", "o/main", key, "p", state="failed", project_id=self.pid, project_role="section")
        self.w.projects[self.pid]["sections"].append({"key": key, "title": key, "summary": key, "repo": "o/main",
                                                      "depends_on": [], "job_id": jid, "tries": tries})
        return jid

    def test_manager_retry_refuses_a_section_at_three_tries(self):
        self.failed_section("a", 3)
        before = len(self.w.projects[self.pid]["changes"])
        rc, out = self.run_("manager", self.plan, "retry", "--key", "a", "--text", "flaky test")
        self.assertEqual(rc, 2, out)
        self.assertNotIn("retry_project_section", [c[0] for c in self.hub.calls])
        self.assertEqual(len(self.w.projects[self.pid]["changes"]), before)

    def test_manager_retry_leaves_a_dead_auto_job_to_the_hubs_auto_retry(self):
        jid = self.failed_section("a", 1)
        self.w.jobs[jid]["state"] = "dead"
        self.w.projects[self.pid]["drive"] = "auto"
        rc, out = self.run_("manager", self.plan, "retry", "--key", "a", "--text", "x")
        self.assertEqual(rc, 2, out)
        self.assertNotIn("retry_project_section", [c[0] for c in self.hub.calls])
        self.w._set_flag(jid, "helpmee", "auto-retry gave up", "service:hub")
        rc, out = self.run_("manager", self.plan, "retry", "--key", "a", "--text", "x")
        self.assertEqual(rc, 0, out)

    def test_manager_retry_of_a_failed_section_posts_a_manager_change(self):
        jid = self.failed_section("a", 1)
        rc, out = self.run_("manager", self.plan, "retry", "--key", "a", "--text", "flaky test")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.project_view(self.w.projects[self.pid])["sections"][0]["state"], "ready")
        ch = self.w.projects[self.pid]["changes"][-1]
        self.assertTrue(ch["text"].startswith("manager: "), ch)
        self.assertIn(jid, ch["text"])
        self.assertIn("flaky test", ch["text"])

    def test_manager_put_sections_follows_the_drive_and_locks_active_sections(self):
        self.sections(("a", []), ("b", []))
        self.w.projects[self.pid]["sections"][0]["job_id"] = self.w.create_job("work", "o/main", "a", "p", state="building")
        cur = [{"key": "a", "title": "a", "summary": "a", "repo": "o/main", "depends_on": []},
               {"key": "b", "title": "b", "summary": "b", "repo": "o/main", "depends_on": []}]
        rc, out = self.run_("manager", self.plan, "put-sections", "--file", self.file(json.dumps(cur)), *EST)
        self.assertEqual(rc, 2, out)
        self.assertIn("PLAN", out)
        self.w.projects[self.pid]["drive"] = "auto"
        changed = [dict(cur[0], summary="other"), cur[1]]
        rc, out = self.run_("manager", self.plan, "put-sections", "--file", self.file(json.dumps(changed)), *EST)
        self.assertEqual(rc, 2, out)
        rc, out = self.run_("manager", self.plan, "put-sections", "--file", self.file(json.dumps(cur[1:])), *EST)
        self.assertEqual(rc, 2, out)
        self.assertNotIn("put_project_sections", [c[0] for c in self.hub.calls])
        fixed = [cur[0], dict(cur[1], summary="better"), {"key": "c", "title": "c", "summary": "c", "repo": "o/main", "priority": 1}]
        rc, out = self.run_("manager", self.plan, "put-sections", "--file", self.file(json.dumps(fixed)), *EST)
        self.assertEqual(rc, 0, out)
        self.assertEqual([s["key"] for s in self.w.projects[self.pid]["sections"]], ["a", "b", "c"])

    def test_manager_new_job_uses_the_pm_fault_key_and_posts_a_manager_change(self):
        jid = self.failed_section("a", 3)
        rc, out = self.run_("manager", self.plan, "new-job", "--fault", "failed:%s" % jid, "--title", "Fix a", "--priority", "1",
                            "--prompt-file", self.file("fix the failing test"), "--repo", "o/main",
                            "--related-repo", "o/side")
        self.assertEqual(rc, 0, out)
        made = [j for j in self.w.jobs.values() if j.get("idempotency_key") == "pm:failed:%s" % jid]
        self.assertEqual(len(made), 1)
        self.assertEqual((made[0]["prompt"], made[0]["related_repos"], made[0]["priority"]), ("fix the failing test", ["o/side"], 1))
        ch = self.w.projects[self.pid]["changes"][-1]
        self.assertTrue(ch["text"].startswith("manager: "), ch)
        self.assertIn(made[0]["id"], ch["text"])

    def test_manager_reads_the_proofs_of_its_projects_jobs_only(self):
        jid = self.failed_section("a", 1)
        self.w.proofs.append({"job_id": jid, "step": "1", "kind": "test-green", "exit_code": 0})
        rc, out = self.run_("manager", self.plan, "proofs", "--job", jid)
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(out.splitlines()[0])["kind"], "test-green")
        self.assertEqual(self.run_("manager", self.plan, "proofs", "--job", self.plain)[0], 2)
        self.assertEqual(self.run_("qualifier", self.plan, "proofs", "--job", jid)[0], 2)

    def test_manager_new_job_at_the_hub_limit_is_refused_with_escalate_advice(self):
        for n in range(3):
            self.hub.create_project_job(self.pid, "t", "p", "pm:x%d" % n)
        rc, out = self.run_("manager", self.plan, "new-job", "--fault", "stuck:x", "--title", "t", "--priority", "2", "--prompt-file", self.file("p"))
        self.assertEqual(rc, 2, out)
        self.assertIn("manager_limit", out)
        self.assertIn("escalate", out)

    def test_manager_escalate_sets_helpmee_on_the_plan_job_and_posts_a_change(self):
        rc, out = self.run_("manager", self.plan, "escalate", "--text", "needs a paid API key")
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.w.active_flag(self.plan, "helpmee"))
        self.assertEqual(self.w.projects[self.pid]["changes"][-1]["text"], "manager: escalated to the owner: needs a paid API key")

    def test_a_change_that_claims_needs_a_proof(self):
        """proof-first step 5: claim words (passes, fixed...) without --proof-file are refused, naming the flag."""
        n = len(self.w.projects[self.pid]["changes"])
        rc, out = self.run_("manager", self.plan, "change", "--kind", "note", "--text", "section 2 passes")
        self.assertEqual(rc, 2, out)
        self.assertIn("--proof-file", out)
        self.assertEqual(len(self.w.projects[self.pid]["changes"]), n)

    def test_a_change_with_a_link_proof_is_stored_with_the_change(self):
        proof = self.file('[{"kind": "link", "url": "https://github.com/o/main/actions/runs/7"}]')
        rc, out = self.run_("manager", self.plan, "change", "--kind", "note", "--text", "section 2 passes",
                            "--proof-file", proof)
        self.assertEqual(rc, 0, out)
        text = self.w.projects[self.pid]["changes"][-1]["text"]
        self.assertTrue(text.startswith("manager: section 2 passes"), text)
        self.assertIn("https://github.com/o/main/actions/runs/7", text)

    def test_escalate_and_answer_take_a_proof_file(self):
        proof = self.file('[{"kind": "ref", "ref": "src/a.py:3"}]')
        rc, out = self.run_("manager", self.plan, "escalate", "--text", "the fix is not verified", "--proof-file", proof)
        self.assertEqual(rc, 0, out)
        self.assertIn("src/a.py:3", self.w.projects[self.pid]["changes"][-1]["text"])
        rc, out = self.run_("manager", self.plan, "escalate", "--text", "it works now")
        self.assertEqual(rc, 2, out)
        self.assertIn("--proof-file", out)

    def test_manager_change_gets_the_prefix_and_other_roles_cannot_use_manager_commands(self):
        rc, out = self.run_("manager", self.plan, "change", "--kind", "note", "--text", "doc updated after drift")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.projects[self.pid]["changes"][-1]["text"], "manager: doc updated after drift")
        for role, job in (("scribe", self.plan), ("qualifier", self.plan), ("manager", self.section), ("manager", self.change)):
            rc, out = self.run_(role, job, "new-job", "--fault", "f", "--title", "t", "--priority", "2", "--prompt-file", self.file("p"))
            self.assertEqual(rc, 2, (role, out))
            self.assertEqual(self.run_(role, job, "escalate", "--text", "x")[0], 2, role)
        self.assertNotIn("create_project_job", [c[0] for c in self.hub.calls])

    # ---- the manager's first-responder and done-gate commands (job a382ce2f)
    def run_gh(self, gh, *argv):
        env = {"OPSCTL_ROLE": "manager", "OPSCTL_JOB_ID": self.plan, "OPSCTL_SETTINGS": os.path.join(self.tmp.name, "none.json")}
        out = io.StringIO()
        return projectcli.main(list(argv), env=env, hub=self.hub, out=out, gh=gh), out.getvalue()

    def test_manager_answers_a_question_of_its_projects_job_and_refuses_another_projects(self):
        self.w.projects[self.pid]["drive"] = "auto"

        def ask(jid, text):
            self.w.questions.append({"id": "q-%s" % jid, "job_id": jid, "text": text, "answer": None, "answered_at": None,
                                     "audience": "steven", "answered_by": None})
            return "q-%s" % jid
        qid = ask(self.section, "which port?")
        theirs = self.w.create_job("work", "o/main", "t", "p", project_id=self.other, project_role="section")
        foreign = ask(theirs, "which db?")
        before = len(self.w.projects[self.pid]["changes"])
        rc, out = self.run_("manager", self.plan, "answer", "--question", foreign, "--text", "postgres")
        self.assertEqual(rc, 2, out)
        self.assertNotIn("answer", [c[0] for c in self.hub.calls])
        self.assertEqual(len(self.w.projects[self.pid]["changes"]), before)
        rc, out = self.run_("manager", self.plan, "answer", "--question", qid, "--text", "8080, see the doc")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.w.questions[-2]["answer"], "8080, see the doc")
        ch = self.w.projects[self.pid]["changes"][-1]
        self.assertTrue(ch["text"].startswith("manager: answered question %s" % qid), ch)
        self.assertEqual(self.run_("manager", self.plan, "answer", "--question", qid, "--text", "again")[0], 2)

    def test_manager_may_not_answer_an_art_direction_question(self):
        self.w.projects[self.pid]["drive"] = "auto"
        for text in ("ART DIRECTION (round 1): Which look?", "HELPMEE (art direction images): no website address"):
            self.w.questions.append({"id": "art", "job_id": self.section, "text": text, "answer": None,
                                     "answered_at": None, "audience": "owner", "answered_by": None})
            rc, out = self.run_("manager", self.plan, "answer", "--question", "art", "--text", "A")
            self.assertEqual(rc, 2, out)
            self.assertIsNone(self.w.questions.pop()["answer"])

    def test_manager_clears_a_devops_flag_only_on_its_projects_jobs(self):
        self.w.projects[self.pid]["drive"] = "auto"
        theirs = self.w.create_job("work", "o/main", "t", "p", project_id=self.other, project_role="section")
        for j in (self.section, theirs):
            self.w._set_flag(j, "devops", "gh auth", "device:d1")
        rc, out = self.run_("manager", self.plan, "clear-flag", "--job", theirs, "--kind", "devops")
        self.assertEqual(rc, 2, out)
        self.assertTrue(self.w.active_flag(theirs, "devops"))
        rc, out = self.run_("manager", self.plan, "clear-flag", "--job", self.section, "--kind", "devops")
        self.assertEqual(rc, 0, out)
        self.assertIsNone(self.w.active_flag(self.section, "devops"))
        self.assertTrue(self.w.projects[self.pid]["changes"][-1]["text"].startswith("manager: cleared devops on job %s" % self.section))

    def test_plan_project_refuses_the_auto_commands_and_posts_nothing(self):
        self.w.questions.append({"id": "q1", "job_id": self.section, "text": "which port?", "answer": None,
                                 "answered_at": None, "audience": "owner", "answered_by": None})
        self.w._set_flag(self.section, "devops", "gh auth", "device:d1")
        before = len(self.w.projects[self.pid]["changes"])
        for argv in (["answer", "--question", "q1", "--text", "8080"],
                     ["clear-flag", "--job", self.section, "--kind", "devops"],
                     ["verify"], ["finish", "--proof-file", self.file("p")]):
            rc, out = self.run_gh(lambda a: (1, "unexpected"), *argv)
            self.assertEqual(rc, 2, (argv, out))
            self.assertIn("AUTO", out)
        self.assertIsNone(self.w.questions[-1]["answer"])
        self.assertTrue(self.w.active_flag(self.section, "devops"))
        self.assertEqual(len(self.w.projects[self.pid]["changes"]), before)

    def test_manager_leaves_an_owner_only_question_open(self):
        self.w.projects[self.pid]["drive"] = "auto"
        self.w.questions.append({"id": "q2", "job_id": self.section, "text": "please pay for the API plan with the credit card",
                                 "answer": None, "answered_at": None, "audience": "steven", "answered_by": None})
        rc, out = self.run_("manager", self.plan, "answer", "--question", "q2", "--text", "yes")
        self.assertEqual(rc, 2, out)
        self.assertIsNone(self.w.questions[-1]["answer"])

    def test_manager_cannot_approve_a_not_achieved_question(self):
        self.w.projects[self.pid]["drive"] = "auto"
        self.w.questions.append({"id": "q3", "job_id": self.section, "text": "NOT ACHIEVED: no result yet\nstep 1: not run (One)",
                                 "answer": None, "answered_at": None, "audience": "steven", "answered_by": None})
        rc, out = self.run_("manager", self.plan, "answer", "--question", "q3", "--text", "APPROVED: it waits")
        self.assertEqual(rc, 2, out)
        self.assertIn("BigBossSteven", out)
        self.assertIsNone(self.w.questions[-1]["answer"])

    SHA = "a" * 40

    def done_section(self, pr):
        jid = self.w.create_job("work", "o/main", "s", "p", state="done", project_id=self.pid, project_role="section",
                                pr_url=pr)
        self.w.projects[self.pid]["sections"].append({"key": "k%d" % len(self.w.projects[self.pid]["sections"]),
                                                      "title": "t", "summary": "s", "repo": "o/main", "depends_on": [],
                                                      "job_id": jid})
        self.w.progress.append({"id": "qp", "job_id": jid, "at": 1, "actor": "device:d1",
                                "text": "qa: verdict=PASS sha=%s pr=%s" % (self.SHA, pr)})
        return jid

    def fake_gh(self, merged=True, main="success"):
        calls = []

        def gh(argv):
            calls.append(list(argv))
            if argv[:2] == ["pr", "view"]:
                return 0, json.dumps({"state": "MERGED" if merged else "OPEN", "mergedAt": "2026-12-19T00:00:00Z" if merged else None,
                                      "headRefOid": self.SHA, "statusCheckRollup": [
                                          {"name": "test", "status": "COMPLETED", "conclusion": "SUCCESS", "detailsUrl": "u"}]})
            if argv[0] == "api":
                return 0, "[]"
            if argv[:2] == ["repo", "view"]:
                return 0, "main\n"
            if argv[:2] == ["run", "list"]:
                return 0, json.dumps([{"conclusion": main, "status": "completed", "url": "https://ci/1", "workflowName": "ci"}])
            return 1, "unexpected"
        gh.calls = calls
        return gh

    def test_verify_and_finish_refuse_an_unmerged_pr_without_calling_the_hub(self):
        self.w.projects[self.pid]["drive"] = "auto"
        self.done_section("https://github.com/o/main/pull/1")
        gh = self.fake_gh(merged=False)
        rc, out = self.run_gh(gh, "verify")
        self.assertEqual(rc, 3, out)
        self.assertFalse(json.loads(out)["ok"])
        rc, out = self.run_gh(gh, "finish", "--proof-file", self.file("proof"))
        self.assertEqual(rc, 2, out)
        self.assertNotIn("finish_project", [c[0] for c in self.hub.calls])

    def test_verify_is_red_without_a_qa_pass_or_with_red_main(self):
        self.w.projects[self.pid]["drive"] = "auto"
        jid = self.done_section("https://github.com/o/main/pull/1")
        self.assertEqual(self.run_gh(self.fake_gh(main="failure"), "verify")[0], 3)
        self.w.progress = [p for p in self.w.progress if p["job_id"] != jid]
        rc, out = self.run_gh(self.fake_gh(), "verify")
        self.assertEqual(rc, 3, out)
        self.assertIn("QA Kevin", out)

    def test_verify_of_a_managed_project_needs_his_pass_only_for_a_risky_pr(self):
        self.w.projects[self.pid].update(drive="auto", mode="managed")
        jid = self.done_section("https://github.com/o/main/pull/1")
        self.w.progress = [p for p in self.w.progress if p["job_id"] != jid]
        for path, rc in (("docs/a.md", 0), ("migrations/0044_x.sql", 3)):
            with self.subTest(path=path):
                rest = self.fake_gh()
                gh = lambda argv: (0, json.dumps([path, None])) if "/files" in argv[1] else rest(argv)
                got, out = self.run_gh(gh, "verify")
                self.assertEqual(got, rc, out)

    def test_verify_is_red_while_a_fast_fix_is_open(self):
        self.w.projects[self.pid].update(drive="auto", state="active")
        self.done_section("https://github.com/o/main/pull/1")
        f = {"id": "f1", "project_id": self.pid, "state": "merged", "fast_pr": "https://github.com/o/main/pull/3"}
        self.w.fast_fixes["f1"] = f
        rc, out = self.run_gh(self.fake_gh(), "verify")
        self.assertEqual(rc, 3, out)
        self.assertIn("pull/3", out)
        f["state"] = "closed"
        self.assertEqual(self.run_gh(self.fake_gh(), "verify")[0], 0)

    def test_finish_with_everything_green_posts_the_proof(self):
        self.w.projects[self.pid].update(drive="auto", state="active")
        for j in (self.section, self.change):
            self.w.jobs[j]["state"] = "done"
        self.done_section("https://github.com/o/main/pull/1")
        gh = self.fake_gh()
        rc, out = self.run_gh(gh, "verify")
        self.assertEqual(rc, 0, out)
        got = json.loads(out)
        self.assertTrue(got["ok"])
        self.assertEqual(got["repos"][0]["url"], "https://ci/1")
        rc, out = self.run_gh(gh, "finish", "--proof-file", self.file("PR 1 merged, CI green; criteria met"))
        self.assertEqual(rc, 0, out)
        self.assertIn(("finish_project", self.pid), self.hub.calls)
        self.assertEqual(self.w.projects[self.pid]["state"], "done")
        self.assertEqual(self.w.projects[self.pid]["changes"][-1]["text"], "manager: verified: PR 1 merged, CI green; criteria met")

    def test_verify_records_no_ci_for_a_repo_without_runs(self):
        self.w.projects[self.pid]["drive"] = "auto"
        self.done_section("https://github.com/o/main/pull/1")
        base = self.fake_gh()

        def gh(argv):
            return (0, "[]") if argv[:2] == ["run", "list"] else base(argv)
        rc, out = self.run_gh(gh, "verify")
        self.assertEqual(rc, 0, out)
        self.assertEqual(json.loads(out)["repos"][0]["ci"], "no CI")

    def test_verify_checks_a_sections_related_repos(self):
        self.w.projects[self.pid]["drive"] = "auto"
        self.done_section("https://github.com/o/main/pull/1")
        self.w.projects[self.pid]["sections"][-1]["related_repos"] = ["o/side"]
        base = self.fake_gh()

        def gh(argv):
            if argv[:2] == ["run", "list"] and "o/side" in argv:
                return 0, json.dumps([{"conclusion": "failure", "status": "completed", "url": "u", "workflowName": "ci"}])
            return base(argv)
        rc, out = self.run_gh(gh, "verify")
        self.assertEqual(rc, 3, out)
        self.assertIn("o/side", [r["repo"] for r in json.loads(out)["repos"]])

    def test_finish_on_an_old_hub_exits_1(self):
        self.w.projects[self.pid].update(drive="auto", state="active")
        self.done_section("https://github.com/o/main/pull/1")
        self.w.finish_route = False
        rc, out = self.run_gh(self.fake_gh(), "finish", "--proof-file", self.file("p"))
        self.assertEqual(rc, 1, out)


if __name__ == "__main__":
    unittest.main()
