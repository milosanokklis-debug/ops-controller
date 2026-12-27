"""Job a7b8b8fb: the project manager (PM) of an AI-managed project or a standing board starts on an event, once, before
BigBossSteven and Devops. Classic projects, a hub without the routes and `standing_board_pm: false` keep today's path."""
import json
import os

from opsctl import limits, settings
from opsctl.hub import HubError
from opsctl.listen.project_scribe import PROJECT_EVERY
from tests.agentsim import ScriptLauncher
from tests.fakes import FakeHandle
from tests.test_listener import Case

BOARD = "general"
PR = "https://github.com/me/app/pull/80"


class PmCase(Case):
    """on_board: the board fields of a job under test."""
    standing = True

    def setUp(self):
        super().setUp()
        self.logs = []
        self.handles = [FakeHandle(ticks=10 ** 7, rc=0, pid=100 + i) for i in range(40)]
        self.launcher.add(*self.handles)
        self.make_board()
        self.L = self.pm_listener()

    def make_board(self):
        self.board, self.on_board = BOARD, {"board_id": BOARD}

    def pm_listener(self, **kw):
        kw.setdefault("standing_board_pm", self.standing)
        return self.make(log=self.logs.append, **kw)

    def roles(self):
        return [env["OPSCTL_ROLE"] for _, env in self.launcher.launched]

    def pms(self):
        return [(c, env) for c, env in self.launcher.launched if env["OPSCTL_ROLE"] == "pm"]

    def end(self, role):
        """The newest run of `role` ends by itself."""
        i = max(i for i, r in enumerate(self.roles()) if r == role)
        self.handles[i].ticks = 0

    def building(self, **kw):
        jid = self.approved(**{**self.on_board, **kw})
        self.run_for(40)
        return jid

    def waiting(self, **kw):
        """An open job no agent of this device works on."""
        jid = self.approved(**{**self.on_board, **kw})
        self.w.jobs[jid]["state"] = "awaiting_approval"
        return jid

    def closed(self, jid, state="failed"):
        self.w.jobs[jid].update(state=state, note="npm: connection reset")

    def said(self, i=-1):
        return self.pms()[i][0].stdin

    def restart_listener(self):
        self.alive = {h.pid: h.ticks > 0 and not h.killed for h in self.handles}
        self.L = self.pm_listener()


class ManagedProject:
    """The board is an active AI-managed project; its PM runs on the plan job."""

    def make_board(self):
        self.board = self.w.create_project("personal", "Big", ["me/app"], state="active")
        self.w.projects[self.board].update(mode="managed", drive="auto")
        self.plan = self.w.create_job("personal", "me/app", "Plan", "p", project_id=self.board, project_role="plan",
                                      state="done", drive="plan")
        self.on_board = {"project_id": self.board, "project_role": "change", "drive": "auto"}


class Events:
    """One test per event. The PM's hub job is `carrier(jid)`."""

    def one_pm(self, event, jid, text=None, about=None):
        self.assertEqual(self.roles().count("pm"), 1, self.logs)
        cmd, env = self.pms()[0]
        self.assertEqual((env["OPSCTL_BOARD_ID"], env["OPSCTL_JOB_ID"]), (self.board, self.carrier(jid)))
        self.assertIn("Event %s: " % event, cmd.stdin)
        self.assertIn(about or jid, cmd.stdin.split("Event %s: " % event)[1].split("\n")[0])
        if text:
            self.assertIn(text, cmd.stdin.split("## Why you were started")[1].split("<<<data:")[1])
        self.assertNotIn("manager", self.roles())

    def test_a_builders_question_goes_to_the_pm_and_to_steven_when_he_leaves_it(self):
        jid = self.building()
        self.hub.ask(jid, "which port does the API use?")
        qid = self.w.open_questions(jid)[0]["id"]
        self.run_for(300)
        self.one_pm("question:%s" % qid, jid, "which port")
        self.assertNotIn("steven", self.roles())
        self.end("pm")
        self.run_for(300)
        self.assertEqual(self.roles(), ["builder", "pm", "steven"])

    def test_an_answered_question_starts_nobody_else(self):
        jid = self.building()
        self.hub.ask(jid, "which port does the API use?")
        self.run_for(60)
        self.hub.answer(self.w.open_questions(jid)[0]["id"], "8080")
        self.w._clear_flag(jid, "question", "hub")
        self.end("pm")
        self.run_for(300)
        self.assertEqual(self.roles().count("pm"), 1)
        self.assertNotIn("steven", self.roles())

    def test_a_qualifiers_question(self):
        jid = self.qualifying(**self.on_board)
        asks = ScriptLauncher(self.hub, [
            (self.qualifier, lambda a: a.job("ask", "--text", "Wait for the UI job or go first?"), 3)])
        self.L = self.pm_listener(launcher=asks)
        self.run_for(20)
        self.L.launcher = self.launcher
        self.run_for(200)
        self.one_pm("question:%s" % self.w.open_questions(jid)[0]["id"], jid, "Wait for the UI job")

    def test_a_failed_job(self):
        jid = self.waiting()
        self.run_for(40)
        self.closed(jid)
        self.run_for(PROJECT_EVERY * 2)
        self.one_pm("failed:%s" % jid, jid, "connection reset")

    def test_a_dead_job(self):
        jid = self.waiting()
        self.run_for(40)
        self.closed(jid, "dead")
        self.run_for(PROJECT_EVERY * 2)
        self.one_pm("dead:%s" % jid, jid)

    def test_a_job_that_fails_again_after_a_retry_is_a_new_event(self):
        jid = self.waiting()
        self.run_for(40)
        self.closed(jid)
        self.run_for(60)
        self.w.jobs[jid]["state"] = "awaiting_approval"
        self.run_for(60)
        self.closed(jid)
        self.run_for(60)
        self.assertEqual(self.roles(), ["pm"], "one run per board at a time")
        self.end("pm")
        self.run_for(60)
        self.assertEqual(self.roles(), ["pm", "pm"])

    def test_a_cancelled_or_a_finished_job_is_no_event(self):
        for state in ("cancelled", "done"):
            jid = self.waiting()
            self.run_for(40)
            self.closed(jid, state)
        self.run_for(PROJECT_EVERY * 2)
        self.assertFalse([e for e, _ in self.pms() if "failed:" in e.stdin or "dead:" in e.stdin])

    def test_a_stalled_flag(self):
        jid = self.building()
        self.w._set_flag(jid, "stalled", "no activity for 3 hours", "device:d1")
        self.run_for(60)
        self.one_pm("stalled:%s" % self.w.active_flag(jid, "stalled")["id"], jid, "no activity")

    def test_a_devops_flag_the_pm_leaves_goes_to_devops(self):
        jid = self.building()
        self.w._set_flag(jid, "devops", "npm install fails", "device:d1")
        self.run_for(300)
        self.one_pm("devops:%s" % self.w.active_flag(jid, "devops")["id"], jid, "npm install fails")
        self.assertNotIn("devops", self.roles())
        self.end("pm")
        self.run_for(300)
        self.assertEqual(self.roles(), ["builder", "pm", "devops"])

    def test_a_flag_of_the_pm_goes_straight_to_devops(self):
        jid = self.building()
        self.w._set_flag(jid, "devops", "PM: the npm login expired", "device:d1")
        self.run_for(120)
        self.assertEqual(self.roles(), ["builder", "devops"])

    def red_ci(self, attempts):
        jid = self.building()
        self.L.ci[PR] = {"job_id": jid, "attempts": attempts}
        self.w._set_flag(jid, "devops", "CI: %s (repo me/app, branch ops/x) fails verify" % PR, "device:d1")
        self.run_for(120)
        return jid

    def test_red_ci_goes_to_the_pm_once_the_builders_tries_are_used_up(self):
        jid = self.red_ci(attempts=4)
        self.one_pm("ci:%s" % PR, jid, "fails verify")
        self.assertNotIn("devops", self.roles())

    def test_red_ci_with_tries_left_goes_to_devops_as_today(self):
        self.red_ci(attempts=3)
        self.assertEqual(self.roles(), ["builder", "devops"])

    def test_an_owner_message_is_read_only_after_its_run_started(self):
        jid = self.waiting()
        self.run_for(5)
        self.L.usage_until = self.w.now + PROJECT_EVERY + 120
        self.run_for(PROJECT_EVERY)
        self.w.owner_message(self.board, "Move the docs job up")
        self.run_for(110)
        self.assertEqual(self.pms(), [])
        self.assertIsNone(self.w.board_entries[0]["read_at"])
        self.run_for(120)
        self.one_pm("message:1", jid, about=self.board)
        self.assertIn("## The owner's message (instructions)\nMove the docs job up", self.said())
        self.assertIsNotNone(self.w.board_entries[0]["read_at"])

    def test_a_message_whose_run_cannot_start_stays_unread_and_is_tried_again(self):
        self.waiting()
        self.run_for(40)
        prepare, self.L.prepare = self.L.prepare, lambda job, role: (_ for _ in ()).throw(OSError("disk full"))
        self.w.owner_message(self.board, "Move the docs job up")
        self.run_for(120)
        self.assertIsNone(self.w.board_entries[0]["read_at"])
        self.assertEqual(len([m for m in self.logs if "cannot prepare" in m]), 1)
        self.L.prepare = prepare
        self.run_for(3600)
        self.assertEqual(self.roles(), ["pm"])
        self.assertIsNotNone(self.w.board_entries[0]["read_at"])

    def test_every_event_starts_one_run_also_after_a_listener_restart(self):
        jid, lost = self.building(), self.waiting()
        self.run_for(40)
        self.hub.ask(jid, "which port does the API use?")
        self.closed(lost)
        self.w.owner_message(self.board, "Move the docs job up")
        self.run_for(120)
        self.assertEqual(self.roles().count("pm"), 1)
        for n in (2, 3):
            self.end("pm")
            self.restart_listener()
            self.run_for(300)
            self.assertEqual(self.roles().count("pm"), n)
        self.end("pm")
        self.restart_listener()
        self.run_for(600)
        events = [c.stdin.split("\nEvent ")[1].split(":")[0] for c, _ in self.pms()]
        self.assertEqual(sorted(events), ["failed", "message", "question"])

    def test_owner_only_and_not_achieved_questions_never_reach_the_pm(self):
        for repo, text in (("me/app", "please pay for the API plan with the credit card"),
                           ("me/other", "NOT ACHIEVED: the other job has no result\nstep 1: not run (One)")):
            self.hub.ask(self.building(repo=repo), text)
            self.run_for(120)
        self.assertEqual(self.pms(), [])
        self.assertIn("steven", self.roles())

    def test_a_pm_that_cannot_start_leaves_the_event_to_todays_path(self):
        jid = self.building()
        prepare = self.L.prepare
        self.L.prepare = lambda job, role: prepare(job, role) if role != "pm" else (_ for _ in ()).throw(OSError("disk full"))
        self.hub.ask(jid, "which port does the API use?")
        self.run_for(120)
        self.assertEqual(self.roles(), ["builder", "steven"])

    def test_the_builder_hears_that_the_pm_restarted_it(self):
        jid = self.building()
        os.makedirs(os.path.join(self.sd, "requests"), exist_ok=True)
        with open(os.path.join(self.sd, "requests", "%s.json" % jid), "w") as f:
            json.dump({"job_id": jid, "note": "the port is 8080", "at": self.w.now, "by": "pm"}, f)
        self.run_for(60)
        self.assertIn("The project manager restarted you. Its note:", self.launcher.launched[1][0].stdin)


class StandingEvents(Events, PmCase):
    qualifier = "qualifier"

    def carrier(self, jid):
        return jid

    def test_a_message_to_a_board_with_only_closed_jobs_runs_on_the_last_one(self):
        jid = self.waiting()
        self.run_for(40)
        self.closed(jid, "cancelled")
        self.run_for(60)
        self.w.owner_message(self.board, "Start the docs job")
        self.run_for(60)
        self.assertEqual(self.pms()[0][1]["OPSCTL_JOB_ID"], jid)

    def test_a_message_to_a_board_without_jobs_waits_for_one_and_is_logged_once(self):
        self.w.owner_message(self.board, "Start the docs job")
        self.run_for(300)
        self.assertEqual(self.pms(), [])
        self.assertEqual(len([m for m in self.logs if "message 1" in m]), 1)
        self.waiting()
        self.run_for(60)
        self.assertEqual(self.roles(), ["pm"])

    def test_a_closed_job_is_read_once(self):
        jid = self.waiting()
        self.run_for(40)
        self.closed(jid)
        before = len([c for c in self.hub.calls if c[:2] == ("job", jid)])
        self.run_for(1200)
        self.assertEqual(len([c for c in self.hub.calls if c[:2] == ("job", jid)]) - before, 1)

    def test_two_boards_have_their_own_pm(self):
        a, b = self.building(), self.building(board_id="hub-fixes", repo="me/other")
        self.hub.ask(a, "which port?")
        self.hub.ask(b, "which host?")
        self.run_for(60)
        self.assertEqual(sorted(env["OPSCTL_BOARD_ID"] for _, env in self.pms()), ["general", "hub-fixes"])

    def test_a_job_without_a_board_keeps_todays_path(self):
        jid = self.building(board_id=None)
        self.hub.ask(jid, "which port?")
        self.run_for(60)
        self.assertEqual(self.roles(), ["builder", "steven"])


class ManagedEvents(ManagedProject, Events, PmCase):
    standing = False  # the setting is about standing boards only
    qualifier = "project-qualifier"

    def carrier(self, jid):
        return self.plan

    def section(self, state, **kw):
        jid = self.waiting(project_role="section", section_key="a")
        self.w.jobs[jid].update(state=state, **kw)
        self.w.projects[self.board]["sections"] = [{"key": "a", "title": "A", "summary": "do a", "repo": "me/app", "job_id": jid}]
        return jid

    def test_a_failed_or_dead_section(self):
        jid = self.section("dead")
        self.run_for(PROJECT_EVERY * 2)
        self.one_pm("dead:%s" % jid, jid)

    def test_a_cancelled_section_is_no_event(self):
        self.section("cancelled")
        self.run_for(PROJECT_EVERY * 2)
        self.assertEqual(self.pms(), [])

    def test_stuck_review_and_verify_faults(self):
        self.section("done")
        self.w.projects[self.board].update(verify_requested_at="2026-12-15T00:00:00.000Z")
        self.run_for(PROJECT_EVERY * 2)
        self.end("pm")
        self.run_for(PROJECT_EVERY)
        kinds = [c.stdin.split("\nEvent ")[1].split(":")[0] for c, _ in self.pms()]
        self.assertEqual(sorted(kinds), ["review", "verify"])
        self.assertNotIn("manager", self.roles())

    def test_a_helpmee_is_settled_but_never_the_pms_own(self):
        jid = self.building()
        self.w._set_flag(jid, "helpmee", limits.PREFIX + " approve needs the owner", "device:d1")
        self.w._set_flag(self.plan, "helpmee", "log in to npm", "device:d1")
        self.run_for(120)
        self.assertEqual(self.pms(), [])
        other = self.building(repo="me/other")
        self.w._set_flag(other, "helpmee", "cannot reach the staging db", "device:d1")
        self.run_for(120)
        self.one_pm("helpmee:%s" % self.w.active_flag(other, "helpmee")["id"], other, "staging db")

    def test_qa_kevins_findings_reach_the_pm_before_the_builder_without_a_read_per_poll(self):
        jid, sha = self.building(), "a" * 40
        os.makedirs(os.path.join(self.sd, "requests"), exist_ok=True)
        with open(os.path.join(self.sd, "requests", "%s.json" % jid), "w") as f:
            json.dump({"job_id": jid, "kind": "qa-handback", "pr": PR, "sha": sha, "note": "the login test is missing"}, f)
        self.run_for(60)
        self.one_pm("qa-fail:%s:%s" % (jid, sha), jid, "login test")
        reads = len([c for c in self.hub.calls if c[:2] == ("job", jid)])
        self.run_for(600)
        self.assertEqual(len([c for c in self.hub.calls if c[:2] == ("job", jid)]), reads)
        self.end("pm")
        self.run_for(60)
        self.assertEqual(self.roles(), ["builder", "pm", "builder"])

    def test_the_project_usage_cap_gives_todays_path(self):
        jid = self.building()
        self.L._projects_capped = lambda now: True
        self.hub.ask(jid, "which port?")
        self.run_for(120)
        self.assertEqual(self.roles(), ["builder", "steven"])

    def test_an_unreadable_mode_starts_nothing_until_it_can_be_read(self):
        jid = self.building()
        self.restart_listener()
        read = self.hub.get_project
        self.hub.get_project = lambda pid: (_ for _ in ()).throw(HubError("down", 503))
        self.hub.ask(jid, "which port?")
        self.w._set_flag(jid, "devops", "npm install fails", "device:d1")
        self.run_for(300)
        self.assertEqual(self.roles(), ["builder"])
        self.hub.get_project = read
        self.run_for(PROJECT_EVERY)
        self.assertEqual(self.roles(), ["builder", "pm"])


class TodaysPath(PmCase):
    def steven_answers(self):
        self.hub.ask(self.building(), "which port?")
        self.run_for(60)
        self.assertEqual(self.roles(), ["builder", "steven"])

    def test_the_setting_is_on_by_default_and_must_be_true_or_false(self):
        path = os.path.join(self.tmp.name, "settings.json")
        env = {"OPSCTL_SETTINGS": path, "HOME": self.tmp.name}
        for data, want in (({}, True), ({"standing_board_pm": False}, False)):
            with open(path, "w") as f:
                json.dump(data, f)
            self.assertIs(settings.load(env)["standing_board_pm"], want)
        with open(path, "w") as f:
            json.dump({"standing_board_pm": "no"}, f)
        with self.assertRaisesRegex(settings.SettingsError, "standing_board_pm must be true or false"):
            settings.load(env)

    def test_the_setting_off(self):
        self.L = self.pm_listener(standing_board_pm=False)
        self.steven_answers()
        self.assertNotIn(("board_messages",), self.hub.calls)

    def test_a_hub_without_the_routes_is_asked_and_logged_once(self):
        self.w.board_routes = False
        jid = self.waiting()
        self.run_for(40)
        self.closed(jid)
        self.steven_answers()
        self.run_for(600)
        self.assertEqual(self.hub.calls.count(("board_messages",)), 1)
        self.assertEqual(len([m for m in self.logs if "/boards" in m]), 1)

    def test_a_classic_project_never_starts_the_pm_and_its_hub_calls_are_as_before(self):
        calls = []
        for standing in (False, True):
            super().tearDown()
            super().setUp()
            pid = self.w.create_project("personal", "Big", ["me/app"], state="active")
            self.w.projects[pid]["drive"] = "auto"
            self.w.create_job("personal", "me/app", "Plan", "p", project_id=pid, project_role="plan", state="done", drive="plan")
            self.L = self.pm_listener(standing_board_pm=standing)
            self.on_board = {"project_id": pid, "project_role": "change", "drive": "auto"}
            jid, lost = self.building(), self.waiting()
            self.hub.ask(jid, "which port?")
            self.run_for(200)
            self.closed(lost)
            self.w._set_flag(jid, "devops", "npm install fails", "device:d1")
            self.run_for(400)
            self.assertEqual(self.roles(), ["builder", "manager"])
            calls.append([c for c in self.hub.calls if c != ("board_messages",)])
        self.assertEqual(calls[0], calls[1])

    def test_a_paused_classic_project_costs_no_extra_read(self):
        pid = self.w.create_project("personal", "Big", ["me/app"], state="paused")
        self.on_board = {"project_id": pid, "project_role": "change", "drive": "auto"}
        jid = self.building()
        before = self.hub.calls.count(("get_project", pid))
        self.hub.ask(jid, "which port?")
        self.run_for(300)
        self.assertEqual(self.roles(), ["builder", "steven"])
        self.assertEqual(self.hub.calls.count(("get_project", pid)) - before, 1)

    def test_an_idle_hour_reads_no_messages_beyond_the_full_lists(self):
        self.waiting()
        self.hub.changes = lambda since: {"seq": 7, "changed": since != 7}
        self.run_for(3600)
        self.assertEqual(self.hub.calls.count(("board_messages",)), len([c for c in self.hub.calls if c[0] == "jobs"]))
        self.assertEqual([c for c in self.hub.calls if c[0] in ("board", "job")], [])
        self.assertEqual(self.roles(), [])
