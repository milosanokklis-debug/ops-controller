"""Job a382ce2f: in a started project the project-manager answers first (questions, HELPMEE, devops flags), once per
item (`manager:<kind>:<ref>` in tries), before BigBossSteven or Devops; a project in planning takes the usual paths."""
from opsctl.listen.project_scribe import PROJECT_EVERY
from tests.fakes import FakeHandle
from tests.test_listener import Case


class ManagerFirst(Case):
    state = "active"

    def setUp(self):
        super().setUp()
        sec = {"key": "a", "title": "A", "summary": "do a", "repo": "me/app"}
        self.pid = self.w.create_project("personal", "Big", ["me/app"], state=self.state, sections=[sec])
        self.plan = self.w.create_job("personal", "me/app", "Plan", "p", project_id=self.pid, project_role="plan",
                                      state="done", drive="plan")
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, rc=0, pid=100 + i) for i in range(10)])
        self.jid = self.approved(project_id=self.pid, project_role="section", section_key="a", drive="auto")
        self.w.projects[self.pid]["sections"][0]["job_id"] = self.jid
        self.run_for(5)
        self.assertEqual(self.roles(), ["builder"])
        self.L._manager_start = lambda now: None  # the manager runs wait in manager_q

    def roles(self):
        return [env["OPSCTL_ROLE"] for _, env in self.launcher.launched]

    def queued(self, prefix):
        return [k for k in self.L.manager_q if k.startswith(prefix)]

    def test_question_goes_to_manager_first(self):
        self.hub.ask(self.jid, "which port does the API use?")
        qid = self.w.open_questions(self.jid)[0]["id"]
        self.run_for(PROJECT_EVERY + 5)
        self.assertEqual(self.queued("manager:question:"), ["manager:question:%s" % qid])
        entry = self.L.manager_q["manager:question:%s" % qid]
        self.assertEqual(entry["job"]["id"], self.plan)
        self.assertIn(self.jid, entry["trigger"])
        self.assertIn("<<<data:", entry["trigger"])
        self.assertIn("which port", entry["trigger"])
        self.assertEqual(self.roles(), ["builder"])
        self.L.tries["manager:question:%s" % qid] = 1
        self.run_for(60)
        self.assertEqual(self.roles(), ["builder", "steven"])

    def test_a_not_achieved_question_goes_to_steven_not_to_the_manager(self):
        self.hub.ask(self.jid, "NOT ACHIEVED: the other job has no result\nstep 1: not run (One)")
        self.run_for(60)
        self.assertEqual(self.queued("manager:question:"), [])
        self.assertEqual(self.roles(), ["builder", "steven"])

    def test_steven_waits_while_the_manager_runs(self):
        del self.L._manager_start
        self.hub.ask(self.jid, "which port does the API use?")
        self.run_for(PROJECT_EVERY + 5)
        self.run_for(120)
        self.assertEqual(self.roles(), ["builder", "manager"])

    def test_capped_projects_send_the_question_the_usual_way(self):
        self.L._projects_capped = lambda now: True
        self.hub.ask(self.jid, "which port does the API use?")
        self.run_for(PROJECT_EVERY + 5)
        self.assertEqual(self.queued("manager:"), [])
        self.assertEqual(self.roles(), ["builder", "steven"])

    def test_owner_only_question_skips_manager(self):
        self.hub.ask(self.jid, "please pay for the API plan with the credit card")
        self.run_for(PROJECT_EVERY + 5)
        self.assertEqual(self.queued("manager:question:"), [])

    def test_helpmee_goes_to_manager(self):
        self.w._set_flag(self.jid, "helpmee", "cannot reach the staging db", "device:d1")
        self.w._set_flag(self.plan, "helpmee", "manager: escalated", "device:d1")
        self.run_for(PROJECT_EVERY + 5)
        f = self.w.active_flag(self.jid, "helpmee")
        self.assertEqual(self.queued("manager:helpmee:"), ["manager:helpmee:%s" % f["id"]])

    def test_devops_flag_manager_first(self):
        self.w._set_flag(self.jid, "devops", "gh auth expired", "device:d1")
        f = self.w.active_flag(self.jid, "devops")
        self.run_for(PROJECT_EVERY + 5)
        self.assertEqual(self.queued("manager:devops:"), ["manager:devops:%s" % f["id"]])
        self.assertEqual(self.roles(), ["builder"])
        self.L.tries["manager:devops:%s" % f["id"]] = 0  # the daily cap writes 0: it still falls through
        self.run_for(60)
        self.assertEqual(self.roles(), ["builder", "devops"])

    def test_qa_fail_goes_to_manager_before_the_builder_handback(self):
        import json
        import os
        d = os.path.join(self.sd, "requests")
        os.makedirs(d, exist_ok=True)
        sha = "a" * 40
        with open(os.path.join(d, "%s.json" % self.jid), "w") as f:
            json.dump({"job_id": self.jid, "kind": "qa-handback", "pr": "https://github.com/me/app/pull/1", "sha": sha,
                       "note": "the login test is missing"}, f)
        self.run_for(PROJECT_EVERY + 5)
        key = "manager:qa-fail:%s:%s" % (self.jid, sha)
        self.assertEqual(self.queued("manager:qa-fail:"), [key])
        self.assertIn("the login test is missing", self.L.manager_q[key]["trigger"])
        self.assertEqual(self.roles(), ["builder"])
        self.L.tries[key] = 1
        self.run_for(60)
        self.assertEqual(self.roles(), ["builder", "builder"])

    def test_held_qa_fail_reads_no_job_per_poll(self):
        import json
        import os
        d = os.path.join(self.sd, "requests")
        os.makedirs(d, exist_ok=True)
        sha = "b" * 40
        with open(os.path.join(d, "%s.json" % self.jid), "w") as f:
            json.dump({"job_id": self.jid, "kind": "qa-handback", "pr": "https://github.com/me/app/pull/1", "sha": sha,
                       "note": "missing test"}, f)
        self.run_for(PROJECT_EVERY + 5)
        key = "manager:qa-fail:%s:%s" % (self.jid, sha)
        self.assertEqual(self.queued("manager:qa-fail:"), [key])
        reads, job = [], self.hub.job
        self.hub.job = lambda jid, *a, **k: (reads.append(jid), job(jid, *a, **k))[1]
        self.run_for(600)
        self.assertEqual(reads.count(self.jid), 0)
        self.assertEqual(self.roles(), ["builder"])
        self.L.tries[key] = 1
        self.run_for(60)
        self.assertEqual(reads.count(self.jid), 1)
        self.assertEqual(self.roles(), ["builder", "builder"])


class ProjectInPlanning(ManagerFirst):
    state = "planning"

    def test_a_project_in_planning_asks_no_manager_first(self):
        self.hub.ask(self.jid, "which port does the API use?")
        self.run_for(PROJECT_EVERY + 5)
        self.assertEqual(self.roles(), ["builder", "steven"])
        self.w._set_flag(self.jid, "devops", "gh auth expired", "device:d1")
        self.w._set_flag(self.jid, "helpmee", "stuck", "device:d1")
        self.run_for(60)
        self.assertIn("devops", self.roles())
        self.assertEqual([k for k in self.L.manager_q if not k.startswith(("manager:failed:", "manager:stuck:",
                                                                            "manager:stalled:", "manager:review:"))], [])

    def test_nor_with_the_plan_job_known_from_an_owner_message(self):
        project = self.hub.get_project(self.pid)
        self.assertEqual(self.L._plan_job(project)["id"], self.plan)
        self.hub.ask(self.jid, "which port does the API use?")
        self.run_for(60)
        self.assertEqual(self.queued("manager:question:"), [])
        self.assertEqual(self.roles(), ["builder", "steven"])

    test_question_goes_to_manager_first = test_owner_only_question_skips_manager = test_steven_waits_while_the_manager_runs = test_capped_projects_send_the_question_the_usual_way = None
    test_helpmee_goes_to_manager = test_devops_flag_manager_first = test_qa_fail_goes_to_manager_before_the_builder_handback = test_held_qa_fail_reads_no_job_per_poll = None

