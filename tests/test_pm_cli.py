"""`opsctl pm`: what the project manager (PM) of an AI-managed project or a standing board may do. Every action names its
reason, is held to the board's limits first and is logged on the board."""
import io
import json
import os
import unittest
from unittest import mock

from opsctl import cli, limits, owner_path, projectcli, state
from opsctl.hub import CliHub, HubError
from tests.fakes import FakeHubCli, tmpdir
from tests.memhub3 import World
from tests.test_pm_limits import DOC, SECTIONS, Recorder

try:
    from opsctl import pmcli
except ImportError:
    pmcli = None

FIX = "Fix the failing date test in the parser"
STANDING = "general-work"
WHY = "the doc says so"
PR = "https://github.com/o/main/pull/7"
ASKS = {"--text": "Press login", "--why": "the token ended", "--tried": "a restart, twice", "--recommend": "log in today"}
NOTE = "Press login\nWhy: the token ended\nTried: a restart, twice\nRecommendation: log in today"
READS = ("job", "get_project", "board", "board_chat")
SAME = object()


def record(event, board, job):
    """What the listener saved about the PM run it started."""
    return {"role": "pm", "pid": 4242, "session_id": "s", "key": "pm:" + event, "board": board, "job_id": job}


class PmCase(unittest.TestCase):
    """A managed project and a standing board of the same lane, each with an event job."""

    def setUp(self):
        self.assertIsNotNone(pmcli, "opsctl.pmcli is missing")
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.state = os.path.join(self.tmp.name, "state")
        self.w = World()
        self.pid = self.w.create_project("work", "Big", ["o/main", "o/side"], doc=DOC, doc_version=1, state="active",
                                         sections=SECTIONS)
        self.p = self.w.projects[self.pid]
        self.p.update(mode="managed", drive="auto", limits=None, limits_draft=None)
        self.hub = Recorder(self.w.device("d1", "work"))
        self.plan = self.in_project(role="plan", state="approved")
        self.event = self.on_board()
        self.gh_calls = []

    def in_project(self, role="change", **kw):
        return self.w.create_job("work", "o/main", role, "p", **{"project_id": self.pid, "project_role": role,
                                                                 "drive": "auto", "state": "building", **kw})

    def on_board(self, board=STANDING, **kw):
        return self.w.create_job("work", kw.pop("repo", "o/main"), kw.pop("title", "Fix"), kw.pop("prompt", "p"),
                                 **{"board_id": board, "drive": "auto", "state": "building", **kw})

    def gh(self, argv):
        if argv[0] == "api":
            return 0, "[]"
        self.gh_calls.append(argv)
        return 0, json.dumps({"state": "OPEN", "mergedAt": None, "headRefOid": "abc", "statusCheckRollup": [
            {"__typename": "CheckRun", "name": "verify", "status": "COMPLETED", "conclusion": "FAILURE",
             "detailsUrl": "https://ci.test/1"}]})

    def run_(self, *argv, board=None, job=None, role="pm", main=None, event="failed:x", started=SAME):
        """started: the listener's record of the run, None without one; by default it agrees with the environment."""
        board = board or self.pid
        env = {"OPSCTL_ROLE": role, "OPSCTL_JOB_ID": job or (self.plan if board == self.pid else self.event),
               "OPSCTL_STATE_DIR": self.state, "OPSCTL_BOARD_ID": board, "OPSCTL_PM_EVENT": event}
        out = io.StringIO()
        if started is SAME:
            started = record(event, board, env["OPSCTL_JOB_ID"])
        run = {} if main else {"run": lambda: started}
        rc = (main or pmcli.main)(list(argv), env=env, hub=self.hub, out=out, gh=self.gh, **run)
        return rc, out.getvalue()

    def done(self, *argv, **kw):
        rc, out = self.run_(*argv, **kw)
        self.assertEqual(rc, 0, out)
        return out

    def refused(self, *argv, **kw):
        """Exit 2 and no write reached the hub."""
        before = len(self.writes())
        rc, out = self.run_(*argv, **kw)
        self.assertEqual(rc, 2, out)
        self.assertEqual(self.writes()[before:], [])
        return out

    def writes(self):
        return [c[0] for c in self.hub.sent if c[0] not in READS]

    def log(self, board=None):
        return self.w.board_log(board) if board and board != self.pid else \
            [c["text"] for c in self.p["changes"] if c["text"].startswith("manager:")]

    def question(self, jid, text="which port?", audience="steven"):
        qid = "q%d" % (len(self.w.questions) + 1)
        self.w.questions.append({"id": qid, "job_id": jid, "text": text, "answer": None, "answered_at": None,
                                 "audience": audience, "answered_by": None})
        return qid

    def file(self, text):
        path = os.path.join(self.tmp.name, "in-%d" % len(os.listdir(self.tmp.name)))
        with open(path, "w") as f:
            f.write(text)
        return path

    def new_job(self, prompt=FIX, *more, title="Fix the parser", fault="failed:x"):
        return ("new-job", "--fault", fault, "--title", title, "--prompt-file", self.file(prompt), "--why", WHY, *more)

    def said(self, board, text="Do it"):
        """The event of the run an owner message on this board starts."""
        return "message:%d" % self.w.owner_message(board, text)

    def order(self, prompt=FIX, *more, title="Fix the parser"):
        return ("new-job", "--title", title, "--prompt-file", self.file(prompt), "--why", WHY, *more)

    def helpmees(self):
        return [(f["job_id"], f["reason"]) for f in self.w.flags if f["kind"] == "helpmee" and f["cleared_at"] is None]

    def ask(self, *more, **parts):
        """An escalation with its four parts; parts changes one, None leaves it out."""
        said = {**ASKS, **{"--" + k: v for k, v in parts.items()}}
        return ("escalate", *(x for k, v in said.items() if v is not None for x in (k, v)), *more)

    def boards(self):
        """(board, a job on it) for the project and the standing board."""
        return (self.pid, self.in_project()), (STANDING, self.on_board())


class PowersTest(PmCase):
    """One test per command: what reaches the hub, and the log entry with the reason, on both kinds of board."""

    def test_answer(self):
        for board, jid in self.boards():
            with self.subTest(board=board):
                qid = self.question(jid)
                self.done("answer", "--job", jid, "--question", qid, "--text", "8080", "--why", WHY, board=board)
                q = next(q for q in self.w.questions if q["id"] == qid)
                self.assertEqual((q["answer"], q["answered_by"]), ("8080", "device:d1"))
                self.assertEqual(self.log(board), ["manager: answer: %s (question %s on job %s: 8080)" % (WHY, qid, jid)])

    def test_approve(self):
        for board, jid in self.boards():
            with self.subTest(board=board):
                self.w.jobs[jid]["state"] = "awaiting_approval"
                self.done("approve", "--job", jid, "--why", WHY, board=board)
                self.assertEqual(self.w.jobs[jid]["state"], "approved")
                self.assertEqual(self.log(board), ["manager: approve: %s (job %s)" % (WHY, jid)])

    def test_priority(self):
        for board, jid in self.boards():
            with self.subTest(board=board):
                self.done("priority", "--job", jid, "--to", "0", "--why", WHY, board=board)
                self.assertEqual(self.w.jobs[jid]["priority"], 0)
                self.assertEqual(self.log(board), ["manager: priority: %s (job %s to 0)" % (WHY, jid)])

    def test_move_to_another_board(self):
        for (board, jid), to in zip(self.boards(), (STANDING, self.pid)):
            with self.subTest(board=board):
                self.hub.sent.clear()
                self.done("move", "--job", jid, "--to", to, "--why", WHY, board=board)
                self.assertEqual([c for c in self.hub.sent if c[0] == "move_job"], [("move_job", (jid, to), {})])
                self.assertEqual(len(self.writes()), 2)  # the move and its log entry
                self.assertEqual(self.log(board), ["manager: move: %s (job %s to %s)" % (WHY, jid, to)])

    def test_a_move_the_hub_refuses_shows_its_reason_and_is_not_logged(self):
        jid = self.in_project(role="section")
        rc, out = self.run_("move", "--job", jid, "--to", STANDING, "--why", WHY)
        self.assertEqual(rc, 1, out)
        self.assertIn("a project's section job stays on its project", out)
        self.assertEqual(self.log(), [])

    def test_cancel_of_a_job_the_hub_or_the_pm_made(self):
        for board, key in ((self.pid, "project:%s:section:a:1" % self.pid), (self.pid, "project:%s:job:pm:failed:x" % self.pid),
                           (STANDING, "pm:%s:failed:x" % STANDING)):
            with self.subTest(key=key):
                jid = (self.in_project if board == self.pid else self.on_board)(idempotency_key=key)
                before = len(self.log(board))
                self.hub.sent.clear()
                self.done("cancel", "--job", jid, "--why", WHY, board=board)
                self.assertEqual(self.w.jobs[jid]["state"], "cancelled")
                self.assertEqual(len(self.writes()), 2)
                self.assertEqual([c for c in self.hub.sent if c[0] == "cancel_job"], [("cancel_job", (jid, "PM: " + WHY), {})])
                self.assertEqual(self.log(board)[before:], ["manager: cancel: %s (job %s)" % (WHY, jid)])

    def test_cancel_of_a_persons_job_or_the_plan_job_is_the_owners(self):
        for board, key in ((self.pid, None), (self.pid, "project:%s:job:console-1" % self.pid), (self.pid, "project:%s:plan" % self.pid),
                           (STANDING, None), (STANDING, "console-1")):
            with self.subTest(board=board, key=key):
                jid = (self.in_project if board == self.pid else self.on_board)(idempotency_key=key)
                self.assertIn("escalate", self.refused("cancel", "--job", jid, "--why", WHY, board=board))
                self.assertEqual(self.w.jobs[jid]["state"], "building")

    def test_cancel_of_a_closed_job_is_refused(self):
        for state in ("done", "failed", "dead", "cancelled"):
            jid = self.on_board(state=state, idempotency_key="pm:x:" + state)
            self.assertIn(state, self.refused("cancel", "--job", jid, "--why", WHY, board=STANDING))

    def test_one_new_job_per_question(self):
        argv = self.new_job(fault="question:q7")
        first, second = (self.done(*argv).split()[-1] for _ in range(2))
        self.assertEqual(first, second)
        self.assertEqual(self.w.jobs[first]["idempotency_key"], "pm:question:q7")

    def test_retry_of_a_failed_or_dead_job(self):
        for board, jid in self.boards():
            for n, state in enumerate(("failed", "dead")):
                with self.subTest(board=board, state=state):
                    self.w.jobs[jid]["state"] = state
                    self.done("retry", "--job", jid, "--why", WHY, board=board)
                    self.assertEqual(self.w.jobs[jid]["state"], "qualifying")
                    self.assertEqual(self.log(board)[n], "manager: retry: %s (job %s)" % (WHY, jid))

    def test_only_a_failed_or_dead_job_is_retried(self):
        for state in ("building", "cancelled", "done"):
            jid = self.on_board(state=state)
            self.assertIn(state, self.refused("retry", "--job", jid, "--why", WHY, board=STANDING))

    def test_restart_writes_the_listeners_request_file(self):
        for board, jid in self.boards():
            with self.subTest(board=board):
                self.done("restart", "--job", jid, "--why", WHY, board=board)
                with open(os.path.join(self.state, "requests", jid + ".json")) as f:
                    rq = json.load(f)
                self.assertEqual((rq["job_id"], rq["note"], rq["by"]), (jid, WHY, "pm"))
                self.assertEqual(self.log(board), ["manager: restart: %s (job %s)" % (WHY, jid)])

    def test_a_restart_that_would_do_nothing_is_not_logged_as_done(self):
        jid = self.on_board(state="approved")
        self.assertIn("approved", self.refused("restart", "--job", jid, "--why", WHY, board=STANDING))
        self.assertFalse(os.path.exists(os.path.join(self.state, "requests", jid + ".json")))

    def test_devops_sets_a_flag_that_names_the_pm(self):
        for board, jid in self.boards():
            with self.subTest(board=board):
                self.done("devops", "--job", jid, "--why", "the runner is offline", board=board)
                self.assertEqual(self.w.active_flag(jid, "devops")["reason"], "PM: the runner is offline")
                self.assertEqual(self.log(board), ["manager: devops: the runner is offline (job %s)" % jid])

    def test_devops_leaves_a_flag_that_is_already_set_and_gives_it_the_finding(self):
        jid = self.on_board(holder="d1", lease_expires_at=self.w.now + 600)
        self.w._set_flag(jid, "devops", "gh says 401", "device:d1")
        self.done("devops", "--job", jid, "--why", "the runner is offline", board=STANDING)
        self.assertEqual(self.w.active_flag(jid, "devops")["reason"], "gh says 401")
        self.assertIn("PM: the runner is offline", [p["text"] for p in self.w.progress if p["job_id"] == jid])
        self.assertEqual(len(self.log(STANDING)), 1)

    def test_new_job_in_the_project(self):
        jid = self.done(*self.new_job()).split()[-1]
        job = self.w.jobs[jid]
        self.assertEqual((job["project_id"], job["idempotency_key"], job["prompt"]), (self.pid, "pm:failed:x", FIX))
        self.assertEqual(self.log(), ["manager: new-job: %s (job %s for failed:x: Fix the parser)" % (WHY, jid)])

    def test_new_job_on_a_standing_board_starts_and_lands_on_that_board(self):
        jid = self.done(*self.new_job(), board=STANDING).split()[-1]
        job = self.w.jobs[jid]
        self.assertEqual((job["board_id"], job["state"], job["repo"], job["idempotency_key"]),
                         (STANDING, "qualifying", "o/main", "pm:%s:failed:x" % STANDING))
        self.assertEqual(self.log(STANDING), ["manager: new-job: %s (job %s for failed:x: Fix the parser)" % (WHY, jid)])

    def test_new_job_for_an_event_job_without_a_repo_leaves_the_repo_to_the_qualifier(self):
        self.w.jobs[self.event]["repo"] = ""
        jid = self.done(*self.new_job(), board=STANDING).split()[-1]
        self.assertIsNone(self.w.jobs[jid]["repo"])

    def test_a_hub_boards_new_job_gets_the_priority_that_puts_it_there(self):
        hub = Recorder(self.w.device("d2", "hub"))
        for board in ("hub-fixes", "agent-improvement", "general-hub"):
            with self.subTest(board=board):
                self.hub = hub
                event = self.w.create_job("hub", "o/main", "Fix", "p", board_id=board, state="building")
                jid = self.done(*self.new_job(), board=board, job=event).split()[-1]
                self.assertEqual(self.w.jobs[jid]["board_id"], board)

    def test_a_draft_of_the_same_fault_is_submitted_whatever_its_new_title(self):
        submit = self.hub.submit_job
        self.hub.submit_job = lambda jid: (_ for _ in ()).throw(HubError("down", 503))
        self.assertEqual(self.run_(*self.new_job(), board=STANDING)[0], 1)
        self.hub.submit_job = submit
        jid = self.done(*self.new_job(title="Repair the parser"), board=STANDING).split()[-1]
        self.assertNotEqual(self.w.jobs[jid]["state"], "draft")

    def test_the_same_fault_starts_one_job(self):
        for board in (self.pid, STANDING):
            with self.subTest(board=board):
                self.assertEqual(self.done(*self.new_job(), board=board), self.done(*self.new_job(), board=board))

    def test_the_hubs_cap_on_new_jobs_says_escalate(self):
        for board in (self.pid, STANDING):
            with self.subTest(board=board):
                for n in range(3):
                    self.done(*self.new_job(fault="f%d" % n), board=board)
                rc, out = self.run_(*self.new_job(fault="f3"), board=board)
                self.assertEqual(rc, 2)
                self.assertIn("escalate", out)
                self.assertEqual(len(self.log(board)), 3)

    def test_clear_flag(self):
        for board, jid in self.boards():
            for kind in ("devops", "stalled"):
                with self.subTest(board=board, kind=kind):
                    self.w._set_flag(jid, kind, "x", "device:d1")
                    self.done("clear-flag", "--job", jid, "--kind", kind, "--why", WHY, board=board)
                    self.assertIsNone(self.w.active_flag(jid, kind))
                    self.assertIn("manager: clear-flag: %s (%s on job %s)" % (WHY, kind, jid), self.log(board))

    def test_a_helpmee_is_not_the_pms_to_clear(self):
        self.w._set_flag(self.event, "helpmee", "x", "device:d1")
        self.refused("clear-flag", "--job", self.event, "--kind", "helpmee", "--why", WHY, board=STANDING)
        self.assertEqual(len(self.helpmees()), 1)

    def test_note(self):
        for board, jid in self.boards():
            self.done("note", "--why", "gone on its own", board=board)
            self.assertEqual(self.log(board), ["manager: note: gone on its own"])
            self.assertEqual(self.writes()[-1:], ["add_project_change" if board == self.pid else "log_board"])

    def test_escalate_sets_one_helpmee_on_the_event_job(self):
        for board, jid in ((self.pid, self.plan), (STANDING, self.event)):
            with self.subTest(board=board):
                self.done(*self.ask(), board=board)
                self.assertIn((jid, "PM: " + NOTE), self.helpmees())
                (entry,) = self.log(board)
                self.assertTrue(entry.startswith("manager: escalate: the token ended ("), entry)
                for part in ASKS.values():
                    self.assertIn(part, entry)

    def test_the_owner_is_reached_from_a_board_whose_jobs_are_all_done(self):
        self.w.jobs[self.event]["state"] = "done"
        self.done(*self.ask(), board=STANDING)
        self.assertEqual(self.helpmees(), [(self.event, "PM: " + NOTE)])

    def test_a_second_escalation_is_kept_for_when_the_first_is_answered(self):
        self.done(*self.ask())
        out = self.done(*self.ask(text="Pay the bill"))
        self.assertIn("kept", out)
        self.assertEqual((len(self.helpmees()), len(self.log())), (1, 2))
        (item,) = owner_path.items(self.state).values()
        self.assertEqual((item["job"], item["note"]), (self.plan, NOTE.replace("Press login", "Pay the bill")))
        self.done(*self.ask(text="Pay the bill"))
        self.assertEqual(len(owner_path.items(self.state)), 1)


class ShowTest(PmCase):
    def test_the_open_jobs_with_what_the_pm_needs(self):
        for board, jid in self.boards():
            with self.subTest(board=board):
                self.w.jobs[jid].update(title="Parser", state="review", state_since=self.w.now - 7200, pr_url=PR, pr_urls=[PR])
                self.w._set_flag(jid, "devops", "x", "device:d1")
                self.question(jid)
                os.makedirs(self.state, exist_ok=True)
                entries = [{"seq": 1, "at": 1, "text": "old"}, {"seq": 2, "at": 2, "text": "opened the PR"}]
                with open(os.path.join(self.state, "state.json"), "w") as f:
                    json.dump({"listener": {"progress": {jid: {"cursor": 2, "entries": entries}}}}, f)
                self.hub.sent.clear()
                shown = json.loads(self.done("show", board=board))
                job = next(j for j in shown["jobs"] if j["id"] == jid)
                self.assertEqual((job["title"], job["state"], job["flags"], job["open_questions"]),
                                 ("Parser", "review", ["devops"], 1))
                self.assertEqual((job["state_since"], job["last_progress"]), (self.w.now - 7200, {"at": 2, "text": "opened the PR"}))
                self.assertEqual(job["prs"], [{"pr": PR, "merged": False, "ci": "red", "failing": ["verify"]}])
                self.assertEqual([c[0] for c in self.hub.sent], ["board", "board_chat"], "one read of each, nothing more")

    def test_waiting_time_in_minutes(self):
        jid = self.on_board(state="awaiting_approval", state_since=0)
        job = next(j for j in json.loads(self.done("show", board=STANDING))["jobs"] if j["id"] == jid)
        self.assertGreater(job["waiting_min"], 60 * 24 * 365)

    def test_closed_jobs_are_listed_and_their_ci_is_not_read(self):
        jid = self.on_board(state="failed", pr_url=PR, pr_urls=[PR])
        shown = json.loads(self.done("show", board=STANDING))
        self.assertIn(jid, [j["id"] for j in shown["jobs"]])
        self.assertEqual(self.gh_calls, [])

    def test_a_pr_that_cannot_be_read_says_so(self):
        self.on_board(state="review", pr_url=PR, pr_urls=[PR])
        self.gh = lambda argv: (1, "HTTP 502")
        shown = json.loads(self.done("show", board=STANDING))
        self.assertIn("502", next(j for j in shown["jobs"] if j["prs"])["prs"][0]["error"])

    def test_the_log_is_shown(self):
        self.done("note", "--why", "seen", board=STANDING)
        self.assertEqual([e["text"] for e in json.loads(self.done("show", board=STANDING))["log"]], ["manager: note: seen"])

    def test_one_job_in_full(self):
        shown = json.loads(self.done("show", "--job", self.event, board=STANDING))
        self.assertEqual((shown["id"], shown["prompt"]), (self.event, "p"))
        self.refused("show", "--job", self.plan, board=STANDING)


class LimitsTest(PmCase):
    """What the limits keep for the owner: exactly one HELPMEE, one log entry and no action."""

    def assert_stopped(self, board, key, *argv, flag_job, main=None, event="failed:x"):
        before = json.dumps([self.w.jobs, self.w.questions, self.p["sections"], self.p["doc"]], default=str)
        for _ in range(2):
            rc, out = self.run_(*argv, board=board, main=main, event=event)
            self.assertEqual(rc, 2, out)
            self.assertIn("needs the owner: %s (" % key, out)
        self.assertEqual(json.dumps([self.w.jobs, self.w.questions, self.p["sections"], self.p["doc"]], default=str), before)
        self.assertEqual([j for j, _ in self.helpmees()], [flag_job])
        self.assertTrue(self.helpmees()[0][1].startswith(limits.PREFIX))
        self.assertEqual(len(self.log(board)), 1, self.log(board))
        self.assertTrue(self.log(board)[0].startswith("manager: " + limits.PREFIX))

    def asks(self, key):
        self.p["limits"] = {"version": 4, "rules": {key: "ask"}, "notes": []}

    def test_an_action_the_owner_kept(self):
        jid = self.in_project()
        failed = self.in_project(state="failed")
        waiting = self.in_project(state="awaiting_approval")
        section = self.in_project(role="section", idempotency_key="project:%s:section:a:1" % self.pid)
        self.w._set_flag(jid, "devops", "x", "device:d1")
        qid = self.question(jid)
        why = ("--why", WHY)
        for key, argv, flag_job in (
                ("answer", ("answer", "--job", jid, "--question", qid, "--text", "8080", *why), jid),
                ("approve", ("approve", "--job", waiting, *why), self.plan),
                ("priority", ("priority", "--job", jid, "--to", "1", *why), self.plan),
                ("retry", ("retry", "--job", failed, *why), self.plan),
                ("restart", ("restart", "--job", jid, *why), self.plan),
                ("sections", ("move", "--job", jid, "--to", STANDING, *why), self.plan),
                ("sections", ("cancel", "--job", section, *why), self.plan),
                ("new_job", self.new_job(), self.plan),
                ("clear_flag", ("clear-flag", "--job", jid, "--kind", "devops", *why), self.plan)):
            with self.subTest(argv[0], key=key):
                self.asks(key)
                self.assert_stopped(self.pid, key, *argv, flag_job=flag_job)
                self.assertFalse(os.path.exists(os.path.join(self.state, "requests")))
                self.w.person_clear_flag(flag_job, "helpmee")
                self.p["changes"].clear()

    def test_an_owner_message_does_not_lift_the_limit_on_cancel(self):
        self.asks("sections")
        self.assert_stopped(self.pid, "sections", "cancel", "--job", self.in_project(), "--why", WHY, flag_job=self.plan,
                            event=self.said(self.pid, "How far are we?"))

    def test_the_projects_document_and_sections(self):
        section = json.dumps([SECTIONS[0], dict(SECTIONS[1], summary="Show the time")])
        limit = "250"
        for key, argv in (
                ("doc", ("put-doc", "--file", self.file(DOC + "more\n"), "--base-version", "1")),
                ("goal", ("put-doc", "--file", self.file(DOC.replace("Dates are", "Times are")), "--base-version", "1")),
                ("sections", ("put-sections", "--file", self.file(section), "--estimate", "L", "--estimate-reason", "x")),
                ("search_limit", ("search-limit", "--job", self.in_project(), "--limit", limit))):
            with self.subTest(key=key):
                self.asks(key)
                self.assert_stopped(self.pid, key, *argv, flag_job=self.plan, main=projectcli.main)
                self.w.person_clear_flag(self.plan, "helpmee")
                self.p["changes"].clear()

    def test_the_defaults_on_both_boards(self):
        """A standing board has no stored list: the defaults hold there."""
        for board, flag_job in ((self.pid, self.plan), (STANDING, self.event)):
            for key, argv in (
                    ("money", self.new_job("Pay for the pro plan and use it")),
                    ("delete_data", self.new_job("Drop the old orders table")),
                    ("secrets", self.new_job("Use the API key of the other app")),
                    ("publish", self.new_job(title="Publish the release notes")),
                    ("goal", self.new_job("Change the goal of the project")),
                    ("other_lane", self.new_job(FIX, "--repo", "someone/else")),
                    ("other_lane", self.new_job(FIX, "--related-repo", "someone/else"))):
                with self.subTest(board=board, key=key):
                    self.assert_stopped(board, key, *argv, flag_job=flag_job)
                    self.w.person_clear_flag(flag_job, "helpmee")
                    self.p["changes"].clear()
                    self.w.board_entries.clear()

    def test_only_the_event_jobs_repos_are_a_standing_boards_own(self):
        self.on_board(repo="o/elsewhere")
        self.w.jobs[self.event]["related_repos"] = ["o/side"]
        self.done(*self.new_job(FIX, "--repo", "o/side"), board=STANDING)
        self.w.board_entries.clear()
        self.assert_stopped(STANDING, "other_lane", *self.new_job(FIX, "--repo", "o/elsewhere", fault="b"), flag_job=self.event)

    def test_an_approval_of_work_the_owner_keeps(self):
        jid = self.on_board(state="awaiting_approval", prompt="Pay for the pro plan")
        self.assert_stopped(STANDING, "money", "approve", "--job", jid, "--why", WHY, flag_job=self.event)

    def test_an_approval_of_a_handoff_the_owner_keeps(self):
        jid = self.on_board(state="awaiting_approval", handoff="1. Drop the old orders table")
        self.assert_stopped(STANDING, "delete_data", "approve", "--job", jid, "--why", WHY, flag_job=self.event)

    def test_an_approval_of_work_in_another_repo(self):
        jid = self.on_board(state="awaiting_approval", repo="o/elsewhere")
        self.assert_stopped(STANDING, "other_lane", "approve", "--job", jid, "--why", WHY, flag_job=self.event)

    def test_an_answer_or_a_restart_note_the_owner_keeps(self):
        jid = self.on_board()
        qid = self.question(jid)
        self.assert_stopped(STANDING, "secrets", "answer", "--job", jid, "--question", qid, "--text", "Use the API key of the app",
                            "--why", WHY, flag_job=jid)
        self.w.person_clear_flag(jid, "helpmee")
        self.w.board_entries.clear()
        self.assert_stopped(STANDING, "money", "restart", "--job", jid, "--why", "buy the pro plan first", flag_job=self.event)

    def test_the_owners_own_request_is_their_yes_to_a_priority_and_a_new_job(self):
        self.p["limits"] = {"version": 4, "rules": {"priority": "ask", "new_job": "ask"}, "notes": []}
        jid, asked = self.in_project(), self.said(self.pid)
        self.done("priority", "--job", jid, "--to", "0", "--why", WHY, event=asked)
        self.done(*self.order(), event=asked)
        self.assertEqual((self.w.jobs[jid]["priority"], self.helpmees()), (0, []))
        self.p["changes"].clear()
        self.assert_stopped(self.pid, "priority", "priority", "--job", jid, "--to", "1", "--why", WHY, flag_job=self.plan)

    def test_what_else_the_owner_kept_still_stops_a_run_they_started(self):
        for board, flag_job in ((self.pid, self.plan), (STANDING, self.event)):
            for key, argv in (("money", self.order("Pay for the pro plan and use it")),
                              ("other_lane", self.order(FIX, "--repo", "someone/else"))):
                with self.subTest(board=board, key=key):
                    self.assert_stopped(board, key, *argv, flag_job=flag_job, event=self.said(board))
                    self.w.person_clear_flag(flag_job, "helpmee")
                    self.p["changes"].clear()
                    self.w.board_entries.clear()
        failed = self.in_project(state="failed")
        self.asks("retry")
        self.assert_stopped(self.pid, "retry", "retry", "--job", failed, "--why", WHY, flag_job=self.plan,
                            event=self.said(self.pid))


class OwnerRunTest(PmCase):
    """What only a run that an owner message started may do, on both kinds of board."""

    def test_reply(self):
        for board, _ in self.boards():
            with self.subTest(board=board):
                event = self.said(board, "How far are we?")
                self.done("reply", "--text-file", self.file("Two of three are done."), "--why", WHY, board=board, event=event)
                self.assertEqual(self.w.replies(board), [(int(event[8:]), "Two of three are done.")])
                self.assertEqual(self.log(board), ["manager: reply: %s (%s)" % (WHY, event)])

    def test_a_reply_can_propose_a_goal_and_limits_and_changes_neither(self):
        before, event = (self.p["doc"], self.p.get("goal"), self.p["limits"]), self.said(self.pid, "Also do times")
        self.done("reply", "--text-file", self.file("Save this to change it."), "--goal-file", self.file("Dates and times"),
                  "--limits-file", self.file('{"rules": {"priority": "ask"}}'), "--why", WHY, event=event)
        self.assertEqual(self.w.board_entries[-1]["proposal"],
                         {"goal": "Dates and times", "limits": {"rules": {"priority": "ask"}, "notes": []}})
        self.assertEqual((self.p["doc"], self.p.get("goal"), self.p["limits"]), before)

    def test_a_reply_that_the_hub_would_not_take_is_refused_first(self):
        text, why = ("--text-file", self.file("Yes")), ("--why", WHY)
        self.refused("reply", *text, "--limits-file", self.file('{"rules": {"x": "ask"}}'), *why, event=self.said(self.pid))
        self.refused("reply", *text, "--goal-file", self.file("x"), *why, board=STANDING, event=self.said(STANDING))
        for bad in ("  ", "x" * 4001):
            self.refused("reply", "--text-file", self.file(bad), *why, event=self.said(self.pid))

    def test_cancel(self):
        for board, jid in self.boards():
            with self.subTest(board=board):
                event = self.said(board, "Stop it")
                self.done("cancel", "--job", jid, "--why", WHY, board=board, event=event)
                self.assertEqual((self.w.jobs[jid]["state"], self.w.jobs[jid]["note"]), ("cancelled", "cancelled: PM: " + WHY))
                self.assertEqual(self.log(board), ["manager: cancel: %s (job %s)" % (WHY, jid)])
                for state in ("cancelled", "done", "failed", "dead"):
                    self.w.jobs[jid]["state"] = state
                    self.assertIn(state, self.refused("cancel", "--job", jid, "--why", WHY, board=board, event=event))

    def test_the_owner_stops_a_job_whoever_started_it_and_an_event_run_none_the_owner_asked_for(self):
        for board, _ in self.boards():
            with self.subTest(board=board):
                event = self.said(board, "Fix the parser")
                jid = self.done(*self.order(), board=board, event=event).split()[-1]
                self.assertIn("only the owner cancels it", self.refused("cancel", "--job", jid, "--why", WHY, board=board))
                self.done("cancel", "--job", jid, "--why", WHY, board=board, event=self.said(board, "Stop it"))
                self.assertEqual((self.w.jobs[jid]["state"], self.helpmees()), ("cancelled", []))

    def test_the_projects_plan_job_is_never_cancelled(self):
        self.assertIn("plan", self.refused("cancel", "--job", self.plan, "--why", WHY, event=self.said(self.pid)))

    def test_new_jobs_are_one_per_piece_of_work_and_not_counted_as_the_pms(self):
        for board, _ in self.boards():
            with self.subTest(board=board):
                for n in range(3):
                    self.done(*self.new_job(fault="f%d" % n), board=board)
                event = self.said(board, "Fix the parser and the docs")
                first = self.done(*self.order(), board=board, event=event)
                other = self.done(*self.order("Write the docs", title="Write the docs"), board=board, event=event)
                self.assertNotEqual(first, other)
                self.assertEqual(self.done(*self.order(), board=board, event=event), first)
                self.assertEqual(self.done(*self.order("Write the docs", title="Write the docs"), board=board, event=event), other)
                self.assertEqual([self.w.jobs[o.split()[-1]]["idempotency_key"] for o in (first, other)],
                                 ["chat:%s:%s:%d" % (board, event[8:], n) for n in (1, 2)])
                self.assertNotIn(self.w.jobs[other.split()[-1]]["state"], ("draft",))

    def test_a_draft_left_by_other_work_of_the_same_message_stays_a_draft(self):
        submit, event = self.hub.submit_job, self.said(STANDING, "Fix the parser and the docs")
        self.hub.submit_job = lambda jid: (_ for _ in ()).throw(HubError("down", 503))
        self.assertEqual(self.run_(*self.order(), "--why", WHY, board=STANDING, event=event)[0], 1)
        self.hub.submit_job = submit
        docs = self.done(*self.order("Write the docs", title="Write the docs"), board=STANDING, event=event).split()[-1]
        left = next(j for j in self.w.jobs.values() if (j.get("idempotency_key") or "").endswith(event[7:] + ":1"))
        self.assertEqual((left["state"], self.w.jobs[docs]["idempotency_key"][-2:]), ("draft", ":2"))

    def test_the_same_title_in_another_repo_is_another_job(self):
        self.w.jobs[self.event]["related_repos"] = ["o/side"]
        for board, _ in self.boards():
            with self.subTest(board=board):
                event = self.said(board, "Fix the parser in both repos")
                main, side, again = (self.done(*self.order(FIX, "--repo", repo), board=board, event=event)
                                     for repo in ("o/main", "o/side", "O/Side"))
                self.assertNotEqual(main, side)
                self.assertEqual(side, again)
                event = self.said(board, "Fix the parser in both repos, the side one first")
                side = self.done(*self.order(FIX, "--repo", "o/side"), board=board, event=event)
                default = self.done(*self.order(FIX), board=board, event=event)
                self.assertNotEqual(side, default)
                self.assertEqual(self.w.jobs[default.split()[-1]]["repo"], "o/main")
                self.assertEqual(self.done(*self.order(FIX, "--repo", "o/main"), board=board, event=event), default)

    def test_a_repo_given_as_its_url_is_that_repo(self):
        spelled = ("https://github.com/o/main", "https://github.com/O/Main.git", "git@github.com:o/main.git", "O/Main", "o/main")
        self.w.jobs[self.event]["related_repos"] = ["o/side"]
        for board, _ in self.boards():
            with self.subTest(board=board):
                event, before = self.said(board, "Fix the parser"), len(self.w.jobs)
                jobs = {self.done(*self.order(FIX, "--repo", repo, "--related-repo", repo.lower().replace("main", "side")),
                                  board=board, event=event)
                        for repo in spelled}
                self.assertEqual((len(jobs), len(self.w.jobs) - before), (1, 1))
                self.assertEqual(self.w.jobs[jobs.pop().split()[-1]]["repo"], "o/main")
                self.assertEqual(self.helpmees(), [])

    def test_an_unreadable_repo_is_refused_before_a_job_is_made(self):
        event, before = self.said(self.pid, "Fix the parser"), len(self.w.jobs)
        for flag in ("--repo", "--related-repo"):
            rc, out = self.run_(*self.order(FIX, flag, "https://GitHub.com/o/main"), event=event)
            self.assertEqual((rc, len(self.w.jobs)), (2, before), out)
            self.assertIn("not a GitHub repo", out)
        self.assertEqual(self.helpmees(), [])

    def test_asked_again_after_the_hub_chose_the_repo_of_a_job_without_one(self):
        self.w.jobs[self.event].update(repo="", related_repos=[])
        event = self.said(STANDING, "Fix the parser")
        first = self.done(*self.order(), board=STANDING, event=event)
        self.w.jobs[first.split()[-1]]["repo"] = "o/side"
        self.assertEqual(self.done(*self.order(), board=STANDING, event=event), first)

    def test_at_most_five_new_jobs_per_message(self):
        for board, _ in self.boards():
            with self.subTest(board=board):
                event = self.said(board)
                for n in range(5):
                    self.done(*self.order(title="Job %d" % n), board=board, event=event)
                before = len(self.w.jobs)
                rc, out = self.run_(*self.order(title="Job 5"), board=board, event=event)
                self.assertEqual((rc, len(self.w.jobs)), (2, before), out)
                self.assertIn("5 new jobs", out)
                self.done(*self.order(title="Job 5"), board=board, event=self.said(board))

    def orders(self, jid):
        return [("reply", "--text-file", self.file("Yes")), ("cancel", "--job", jid)]

    def test_an_event_run_may_neither_reply_nor_cancel_a_persons_job(self):
        for board, jid in self.boards():
            self.said(board)
            for event in ("failed:x", "", "message:", "message:1 "):
                for argv in self.orders(jid):
                    with self.subTest(board=board, event=event, action=argv[0]):
                        self.assertIn({"reply": "owner's message", "cancel": "only the owner cancels it"}[argv[0]],
                                      self.refused(*argv, "--why", WHY, board=board, event=event))
            self.assertIn("--fault", self.refused(*self.order(), board=board))

    def test_a_message_of_another_board_or_none_starts_no_owner_run(self):
        pm_note = "message:%d" % self.w.board_entry(STANDING, "log", "x", "device:d1")["seq"]
        for board, jid in self.boards():
            for event in (self.said("hub-fixes"), "message:0", "message:99", pm_note):
                for argv in self.orders(jid) + [("priority", "--job", jid, "--to", "0"), self.order()[:-2],
                                                ("remember", "--kind", "open", "--text", "x")]:
                    with self.subTest(board=board, event=event, action=argv[0]):
                        self.assertIn(event, self.refused(*argv, "--why", WHY, board=board, event=event))

    def test_a_hub_without_the_chat_leaves_todays_commands(self):
        self.w.board_chat = False
        for board, jid in self.boards():
            event = self.said(board)
            self.done("priority", "--job", jid, "--to", "0", "--why", WHY, board=board, event=event)
            self.done(*self.new_job(), board=board, event=event)
            for argv in self.orders(jid):
                self.refused(*argv, "--why", WHY, board=board, event=event)
            shown = json.loads(self.done("show", board=board, event=event))
            self.assertEqual((shown["chat"], shown["memory"], shown["results"]), (None, None, None))


class RunIdentityTest(PmCase):
    """The listener's record of the run decides whether it is an owner run; its environment alone never does."""

    def setUp(self):
        super().setUp()
        self.p["limits"] = {"version": 4, "rules": {"priority": "ask", "new_job": "ask"}, "notes": []}

    def six(self, board, jid, message):
        """The commands that differ in an owner run, on a person's job and an owner's memory item."""
        self.done("remember", "--kind", "decision", "--text", "Docs first", "--why", WHY, board=board, event=message)
        item = str(self.w.board_memory[-1]["id"])
        return [argv + ("--why", WHY) for argv in (
            ("reply", "--text-file", self.file("Yes")), ("priority", "--job", jid, "--to", "0"),
            ("new-job", "--title", "Fix the parser", "--prompt-file", self.file(FIX)), ("cancel", "--job", jid),
            ("remember", "--kind", "open", "--text", "x", "--replaces", item), ("forget", "--id", item))]

    def job_of(self, board):
        return self.plan if board == self.pid else self.event

    def test_an_event_run_that_names_an_earlier_owner_message_is_refused(self):
        for board, jid in self.boards():
            message = self.said(board)
            for argv in self.six(board, jid, message):
                with self.subTest(board=board, action=argv[0]):
                    self.assertIn("the listener started", self.refused(
                        *argv, board=board, event=message, started=record("failed:x", board, self.job_of(board))))
            self.assertEqual(self.helpmees(), [])

    def test_the_same_commands_work_when_the_record_is_that_message(self):
        for board, jid in self.boards():
            message = self.said(board)
            for argv in self.six(board, jid, message):
                with self.subTest(board=board, action=argv[0]):
                    self.done(*argv, board=board, event=message, started=record(message, board, self.job_of(board)))

    def test_a_run_cannot_take_the_board_or_the_job_of_another_run(self):
        """The owner run of the standing board is live; this run belongs to the project."""
        message, jid = self.said(STANDING), self.on_board()
        mine = record("failed:x", self.pid, self.plan)
        for started in (mine, dict(mine, key="pm:" + message), dict(mine, key="pm:" + message, board=STANDING),
                        dict(mine, key="pm:" + message, job_id=self.event)):
            for argv in self.six(STANDING, jid, message):
                with self.subTest(started=started, action=argv[0]):
                    self.refused(*argv, board=STANDING, event=message, started=started)

    def test_without_a_record_a_message_is_refused_and_an_event_run_stays_one(self):
        for board, jid in self.boards():
            message = self.said(board)
            for argv in self.six(board, jid, message):
                with self.subTest(board=board, action=argv[0]):
                    self.assertIn("the listener started", self.refused(*argv, board=board, event=message, started=None))
            self.assertIn("only the owner cancels it",
                          self.refused("cancel", "--job", jid, "--why", WHY, board=board, started=None))
            self.done("remember", "--kind", "open", "--text", "CI is slow", "--why", WHY, board=board, started=None)
            self.assertIsNone(self.w.board_memory[-1]["message_seq"])

    def test_the_other_commands_do_not_look_for_the_record(self):
        def main(argv, **kw):
            return pmcli.main(argv, run=lambda: self.fail("looked up"), **kw)
        self.done("note", "--why", WHY, event=self.said(self.pid), main=main)
        self.done("show", event=self.said(self.pid), main=main)


class MemoryTest(PmCase):
    def remember(self, text="Docs before search", kind="decision", *more, **kw):
        return self.done("remember", "--kind", kind, "--text", text, "--why", WHY, *more, **kw)

    def items(self, board=None):
        return [(m["kind"], m["text"], m["message_seq"]) for m in self.w.board_memory if m["board_id"] == (board or self.pid)]

    def test_only_an_owner_run_marks_an_item_as_the_owners(self):
        for board, _ in self.boards():
            with self.subTest(board=board):
                event = self.said(board)
                self.remember(board=board, event=event)
                self.remember("The CI is slow", "open", board=board)
                self.assertEqual(self.items(board), [("decision", "Docs before search", int(event[8:])), ("open", "The CI is slow", None)])
                self.assertEqual(len(self.log(board)), 2)
                self.assertIn("manager: remember: %s (decision" % WHY, self.log(board)[0])

    def test_an_item_is_replaced_and_forgotten(self):
        self.remember()
        item = str(self.w.board_memory[0]["id"])
        self.remember("Search before docs", "decision", "--replaces", item)
        self.assertEqual(self.items(), [("decision", "Search before docs", None)])
        self.done("forget", "--id", item, "--why", "it is done")
        self.assertEqual((self.items(), self.log()[-1]), ([], "manager: forget: it is done (item %s: Search before docs)" % item))

    def test_an_event_run_can_neither_drop_nor_replace_what_the_owner_said(self):
        for board, _ in self.boards():
            with self.subTest(board=board):
                event = self.said(board)
                self.remember(board=board, event=event)
                item, kept = str(self.w.board_memory[-1]["id"]), self.items(board)
                for argv in (("forget", "--id", item), ("remember", "--kind", "open", "--text", "x", "--replaces", item)):
                    self.assertIn("the owner's", self.refused(*argv, "--why", WHY, board=board))
                self.assertEqual(self.items(board), kept)
                self.done("forget", "--id", item, "--why", WHY, board=board, event=self.said(board, "Forget that"))
                self.assertEqual(self.items(board), [])

    def test_another_boards_item_stays(self):
        self.remember(board=STANDING)
        item = str(self.w.board_memory[0]["id"])
        for argv in (("forget", "--id", item), ("remember", "--kind", "open", "--text", "x", "--replaces", item)):
            rc, out = self.run_(*argv, "--why", WHY)
            self.assertEqual(rc, 1, out)
        self.assertEqual(len(self.items(STANDING)), 1)
        self.assertEqual(self.log(), [])

    def test_a_text_that_is_empty_or_too_long_is_refused(self):
        for text in (" ", "x" * 301):
            self.refused("remember", "--kind", "open", "--text", text, "--why", WHY)

    def test_a_full_memory_says_what_to_do(self):
        for n in range(30):
            self.w.device("d1", "work").remember_on_board(self.pid, "open", "item %d" % n)
        rc, out = self.run_("remember", "--kind", "open", "--text", "x", "--why", WHY)
        self.assertEqual(rc, 2, out)
        self.assertIn("forget", out)

    def test_show_has_the_chat_the_memory_and_the_results_of_this_board_only(self):
        for board, _ in self.boards():
            event = self.said(board, "To " + board)
            self.remember("About " + board, board=board, event=event)
            self.done("reply", "--text-file", self.file("From " + board), "--why", WHY, board=board, event=event)
        for board in (self.pid, STANDING):
            with self.subTest(board=board):
                shown = json.loads(self.done("show", board=board))
                self.assertEqual([m["text"] for m in shown["chat"]], ["To " + board, "From " + board])
                self.assertEqual([m["text"] for m in shown["memory"]], ["About " + board])
                self.assertEqual([r["text"].split(":")[1] for r in shown["results"]], [" reply", " remember"])


class RefusalTest(PmCase):
    def every_action(self, jid):
        qid = self.question(jid)
        return [("answer", "--job", jid, "--question", qid, "--text", "x"), ("approve", "--job", jid),
                ("priority", "--job", jid, "--to", "1"), ("retry", "--job", jid), ("restart", "--job", jid),
                ("devops", "--job", jid), ("clear-flag", "--job", jid, "--kind", "devops"), ("note", "--job", jid)]

    def test_a_job_of_another_board(self):
        elsewhere = self.on_board("hub-fixes")
        for board, jid in ((self.pid, self.event), (STANDING, self.plan), (STANDING, elsewhere), (self.pid, "nope")):
            for argv in self.every_action(jid):
                with self.subTest(board=board, action=argv[0]):
                    self.assertIn("not a job of this board", self.refused(*argv, "--why", WHY, board=board))
        self.assertEqual(self.helpmees(), [])

    def test_an_action_without_a_reason(self):
        new_job = self.new_job()[:-2]
        for argv in self.every_action(self.event) + [new_job, self.ask(why=None)]:
            for why in ((), ("--why", "  ")):
                with self.subTest(action=argv[0], why=why):
                    self.assertIn("why", self.refused(*argv, *why, board=STANDING))

    def test_another_role(self):
        for role in ("builder", "qualifier", "manager", "steven", "devops", "scribe", ""):
            for argv in (("show",), ("note", "--why", "x")):
                self.refused(*argv, role=role)

    def test_no_board(self):
        out = io.StringIO()
        rc = pmcli.main(["show"], env={"OPSCTL_ROLE": "pm", "OPSCTL_JOB_ID": self.event}, hub=self.hub, out=out)
        self.assertEqual((rc, self.hub.sent), (2, []))

    def test_a_classic_project_or_one_whose_mode_is_unknown(self):
        jid = self.in_project()
        for mode in ("classic", None):
            self.p["mode"] = mode
            self.refused("priority", "--job", jid, "--to", "0", "--why", WHY)
            self.refused("put-doc", "--file", self.file("x"), "--base-version", "1", main=projectcli.main)

    def test_questions_that_are_not_the_pms(self):
        jid = self.on_board()
        plan_job = self.on_board(drive="plan", state="needs_answers")
        for job, text, audience, says in ((jid, "NOT ACHIEVED: the API is gone", "steven", "BigBossSteven"),
                                          (jid, "NEW REPO o/tool", "steven", "owner"),
                                          (plan_job, "Which one do you like?", "owner", "owner")):
            with self.subTest(text=text):
                qid = self.question(job, text, audience)
                self.assertIn(says, self.refused("answer", "--job", job, "--question", qid, "--text", "x", "--why", WHY,
                                                 board=STANDING))

    def test_a_question_that_is_answered_or_on_another_job(self):
        jid = self.on_board()
        qid = self.question(jid)
        self.refused("answer", "--job", self.event, "--question", qid, "--text", "x", "--why", WHY, board=STANDING)
        self.w._answer(qid, "y", "person:owner")
        self.refused("answer", "--job", jid, "--question", qid, "--text", "x", "--why", WHY, board=STANDING)

    def test_a_plan_job_is_the_owners_to_approve(self):
        jid = self.on_board(drive="plan", state="awaiting_approval")
        self.assertIn("owner", self.refused("approve", "--job", jid, "--why", WHY, board=STANDING))

    def test_a_lane_that_does_not_approve_itself(self):
        self.w.self_approve = False
        jid = self.on_board(state="awaiting_approval")
        rc, _ = self.run_("approve", "--job", jid, "--why", WHY, board=STANDING)
        self.assertEqual((rc, self.w.jobs[jid]["state"], self.log(STANDING)), (1, "awaiting_approval", []))


class ProjectCommandsTest(PmCase):
    """In an AI-managed project the PM also has the manager's document, section, verify and finish commands."""

    def project(self, *argv, **kw):
        return self.run_(*argv, main=projectcli.main, **kw)

    def test_the_document_and_the_sections(self):
        for argv in (("show",), ("doc",), ("put-doc", "--file", self.file(DOC + "x\n"), "--base-version", "1"),
                     ("put-sections", "--file", self.file(json.dumps(SECTIONS)), "--estimate", "L", "--estimate-reason", "x")):
            rc, out = self.project(*argv)
            self.assertEqual(rc, 0, out)

    def test_a_done_section_is_locked(self):
        self.p["sections"][0]["job_id"] = self.in_project(role="section", state="done")
        rc, out = self.project("put-sections", "--file", self.file(json.dumps(SECTIONS[1:])), "--estimate", "L",
                               "--estimate-reason", "x")
        self.assertEqual(rc, 2, out)

    def test_verify_and_finish_in_an_auto_project(self):
        self.gh = lambda argv: (0, "main") if argv[0] == "repo" else (0, "[]")
        self.assertEqual(self.project("verify")[0], 0)
        self.p["drive"] = "plan"
        for argv in (("verify",), ("finish", "--proof-file", self.file("ok"))):
            self.assertEqual(self.project(*argv)[0], 2)

    def test_what_opsctl_pm_does_is_not_there_twice(self):
        for argv in (("answer", "--question", "q1", "--text", "x"), ("retry", "--key", "a", "--text", "x"),
                     ("escalate", "--text", "x"), ("change", "--kind", "note", "--text", "x")):
            self.assertEqual(self.project(*argv)[0], 2)


class OwnerItems(PmCase):
    """What waits for the PM because only the owner decides it: raised in its own form, never settled by the PM."""

    def waiting(self, kind, text, jid=None):
        return self.question(jid or self.job_, owner_path.mark(kind, text))

    def setUp(self):
        super().setUp()
        self.job_ = self.on_board()

    def kept(self, kind, text, args=None):
        before = set(owner_path.items(self.state))
        owner_path.keep(self.state, self.w.jobs[self.job_], kind, text, args)
        (name,) = set(owner_path.items(self.state)) - before
        return name

    def raise_(self, ref, **kw):
        return self.done(*self.ask("--job", self.job_, "--question", ref), board=STANDING, **kw)

    def test_a_missing_part_is_refused(self):
        for part in ("text", "why", "tried", "recommend"):
            for value in (None, "  "):
                with self.subTest(part=part, value=value):
                    self.assertIn(part, self.refused(*self.ask(**{part: value}), board=STANDING))

    def test_a_message_the_owner_would_see_cut_is_refused(self):
        self.assertIn("shorten", self.refused(*self.ask(tried="x" * 1000), board=STANDING))

    def test_a_run_the_listener_has_no_record_of_is_refused(self):
        for started in (None, record("failed:y", STANDING, self.event)):
            self.refused(*self.ask(), board=STANDING, started=started)

    def test_the_owner_gets_the_question_itself_and_one_message(self):
        for kind, text in (("infra", "HELPMEE (infra overrun): 9 USD"), ("sign-in", "Sign in to x.test"), ("confirm", "Press Pay on x.test"),
                           ("new-repo", "NEW REPO o/new"), ("direction", "ART DIRECTION (round 1)"), ("question", "Which plan do we buy?")):
            with self.subTest(kind=kind):
                qid = self.waiting(kind, text)
                self.raise_(qid)
                q = next(q for q in self.w.questions if q["id"] == qid)
                self.assertEqual((q["audience"], q["answer"]), ("owner", None))
                self.assertEqual(q["text"], text if kind in ("sign-in", "confirm", "new-repo", "direction") else "%s\n\nPM: %s" % (text, NOTE))
                self.assertEqual(self.helpmees(), [(self.job_, "PM: %s\n\n%s" % (NOTE, text))])
                self.w._clear_flag(self.job_, "helpmee", "person:owner")

    def test_the_owner_gets_the_button_with_the_message(self):
        asked = []
        self.hub.hub.ask_branch_repair = lambda jid, body: asked.append((jid, body))
        for kind in ("branch-repair", "ref-delete"):
            self.raise_(self.kept(kind, "Delete it", {"repo": "o/main", "why": "it holds a key"}))
            self.assertEqual(asked.pop(), (self.job_, {"repo": "o/main", "why": "PM: %s\n\nit holds a key" % NOTE}))
        self.raise_(self.kept("owner-step", "Buy a domain", {"title": "Buy a domain", "steps": "1. buy", "blocks": "x",
                                                            "fingerprint": "buy"}))
        self.assertEqual([t["steps"] for t in self.w.owner_todos], ["PM: %s\n\n1. buy" % NOTE])
        self.raise_(self.kept("connection", "connection AWS: it is gone."))
        self.assertEqual(self.helpmees(), [(self.job_, "connection AWS: it is gone.\n\nPM: " + NOTE)])
        self.assertEqual(owner_path.items(self.state), {})

    def test_behind_another_helpmee_the_message_is_kept_with_its_item(self):
        self.w._set_flag(self.job_, "helpmee", "PM: which plan?", "device:d1")
        qid, name = self.waiting("sign-in", "Sign in to x.test"), self.kept("helpmee", "the host is gone")
        for ref in (qid, name):
            self.assertIn("kept", self.raise_(ref))
        items = owner_path.items(self.state)
        self.assertEqual({r: (i["note"], i.get("question")) for r, i in items.items()}, {qid: (NOTE, qid), name: (NOTE, None)})
        self.assertEqual(len(self.helpmees()), 1)

    def test_a_run_for_an_item_names_it(self):
        name = self.kept("helpmee", "the host is gone")
        self.assertIn("--question", self.refused(*self.ask(), board=STANDING, event="owner:" + name))

    def test_only_an_open_item_of_this_board(self):
        plain, elsewhere = self.question(self.job_), self.on_board("hub-fixes")
        other = self.waiting("sign-in", "Sign in", elsewhere)
        owner_path.keep(self.state, self.w.jobs[elsewhere], "helpmee", "x")
        (name,) = owner_path.items(self.state)
        for jid, ref in ((self.job_, plain), (self.job_, "nope"), (self.job_, "../state"), (self.job_, other), (elsewhere, other),
                         (self.job_, name), (elsewhere, name)):
            with self.subTest(job=jid, ref=ref):
                self.refused(*self.ask("--job", jid, "--question", ref), board=STANDING)

    def answer(self, ref, text="Go on without it"):
        return ("answer", "--job", self.job_, "--question", ref, "--text", text, "--why", WHY)

    def test_the_pm_never_answers_what_only_the_owner_decides(self):
        refs = [self.waiting(k, t) for k, t in (
            ("infra", "HELPMEE (infra overrun): 9"), ("sign-in", "Open x"), ("confirm", "Press x"), ("new-repo", "o/new"),
            ("direction", "ART DIRECTION (round 1)"), ("question", "please paste the API key"),
            ("imagegen", "HELPMEE (image generator): x"), ("helpmee", projectcli.NOT_ACHIEVED + " x"))]
        refs += [self.kept(k, "x " + k, {}) for k in ("branch-repair", "ref-delete", "connection")]
        for ref in refs:
            with self.subTest(ref=ref):
                self.refused(*self.answer(ref, "yes, approved"), board=STANDING)
        self.assertEqual(len(owner_path.items(self.state)), 3)

    def test_a_login_in_plain_words_is_the_owners_too(self):
        for text in ("HELPMEE: no Stripe login on this PC", "Please log in to npm on the PC", "the GitHub sign-in has expired",
                     "The shop needs a sign-in", "we are not logged in at Vercel", "sign in again on the site",
                     "1. Open the Stripe dashboard and log in with your account", "HELPMEE: a login",
                     "HELPMEE: the owner must log in", "HELPMEE: only the owner can sign in with his Google account",
                     "Please log into Vercel on the PC", "claude login: run it on the PC",
                     "HELPMEE: Vercel asks for the 2FA code", "The login page of Vercel waits for the owner",
                     "the login test is red: Stripe wants a new login", "npm asks for a one-time password",
                     "HELPMEE: Vercel needs the login code from your email", "need the sign-in code Google sent to your phone",
                     "Please log back in to Cloudflare", "the Claude session expired, re-authenticate on the PC",
                     "Approve the OAuth consent for Figma"):
            for ref in (self.waiting("helpmee", text), self.waiting("question", text), self.kept("owner-step", text, {})):
                with self.subTest(text=text, ref=ref):
                    self.assertIn("login", self.refused(*self.answer(ref), board=STANDING))
        for text in ("the login test is slow", "which colour has the sign-in button?", "see the logs in /var/log"):
            self.done(*self.answer(self.waiting("helpmee", text)), board=STANDING)

    def test_the_pm_settles_what_is_not_the_owners(self):
        qid, name = self.waiting("helpmee", "which parser do we take?"), self.kept("helpmee", "the test host is slow")
        self.done(*self.answer(qid), board=STANDING)
        self.assertEqual(self.w.questions[-1]["answer"], "Go on without it")
        self.assertIn("no agent", self.done(*self.answer(name), board=STANDING))
        self.assertEqual(owner_path.items(self.state), {})
        name = self.kept("helpmee", "the test host is slow")
        self.w.jobs[self.job_].update(holder=self.hub.hub.id, lease_expires_at=self.w.now + 900)
        self.done(*self.answer(name), board=STANDING)
        self.assertEqual(owner_path.items(self.state), {})
        self.assertEqual([p["text"] for p in self.w.progress if p["job_id"] == self.job_], ["PM: Go on without it"])
        self.assertEqual(self.helpmees(), [])


class HubCallsTest(unittest.TestCase):
    """The requests of the new hub calls (hub contract v3.109)."""

    def test_paths_and_bodies(self):
        with tmpdir() as tmp:
            fake = FakeHubCli(tmp)
            hub = CliHub(cli="ops-hub", env=fake.env)
            hub.approve_job("j1")
            hub.submit_job("j1")
            hub.set_priority("j1", 0)
            hub.move_job("j1", "general-work")
            hub.put_project_goal("p1", "People find a date")
            hub.retry_job("j1", "why")
            hub.board("general-work")
            hub.log_board("general-work", "manager: x", "j1")
            hub.log_board("general-work", "manager: x")
            hub.board_messages()
            hub.read_board_message(7)
            self.assertEqual([(c[1], c[2], json.loads(c[3]) if len(c) > 3 else None) for c in fake.calls()], [
                ("POST", "/jobs/j1/approve", {}), ("POST", "/jobs/j1/submit", {}),
                ("POST", "/jobs/j1/priority", {"priority": 0}),
                ("POST", "/jobs/j1/board", {"board_id": "general-work"}),
                ("PATCH", "/projects/p1", {"goal": "People find a date"}), ("POST", "/jobs/j1/retry", {"note": "why"}),
                ("GET", "/boards/general-work", None),
                ("POST", "/boards/general-work/log", {"text": "manager: x", "job_id": "j1"}),
                ("POST", "/boards/general-work/log", {"text": "manager: x"}),
                ("GET", "/boards/messages", None), ("POST", "/boards/messages/7/read", {})])

    def test_opsctl_pm_is_a_command(self):
        with mock.patch("sys.stdout", io.StringIO()) as out, mock.patch.dict(os.environ, {"OPSCTL_ROLE": "builder"}):
            self.assertEqual(cli.main(["pm", "show"]), 2)
        self.assertIn("opsctl pm: refused", out.getvalue())


class FastFixLinkTest(PmCase):
    """`fast-fix-link`: the PR of a normal job becomes the permanent PR of a fast fix (hub v3.115)."""

    def setUp(self):
        super().setUp()
        job = self.in_project()
        self.w.fast_fixes["f1"] = {"id": "f1", "project_id": self.pid, "job_id": job, "repo": "o/main", "state": "merged",
                                   "fast_pr": "https://github.com/o/main/pull/3", "permanent_pr": None, "permanent_sha": None,
                                   "undo_pr": None}
        self.w.jobs[self.in_project()]["pr_url"] = PR

    def link(self, pr=PR, fid="f1"):
        return ("fast-fix-link", "--id", fid, "--pr", pr, "--why", WHY)

    def test_the_pr_of_a_normal_job_is_linked_and_logged(self):
        self.done(*self.link())
        f = self.w.fast_fixes["f1"]
        self.assertEqual((f["permanent_pr"], f["permanent_sha"], f["state"]), (PR, None, "merged"))
        self.assertIn(WHY, self.log()[-1])
        self.assertIn(PR, self.log()[-1])

    def test_show_lists_the_records(self):
        self.assertEqual([f["id"] for f in json.loads(self.done("show"))["fast_fixes"]], ["f1"])
        self.w.fast_fix_routes = False
        self.assertEqual(json.loads(self.done("show"))["fast_fixes"], [])

    def test_a_pr_of_another_repo_or_of_no_job_is_refused(self):
        other = "https://github.com/o/side/pull/7"
        self.w.jobs[self.in_project()]["pr_url"] = other
        self.assertIn("o/main", self.refused(*self.link(other)))
        self.refused(*self.link("https://github.com/o/main/pull/8"))
        self.refused(*self.link("https://github.com/o/main/pull/3"))

    def test_an_unknown_fix_an_undone_one_and_a_standing_board_are_refused(self):
        self.refused(*self.link(fid="f2"))
        self.refused(*self.link(), board=STANDING)
        self.w.fast_fixes["f1"]["undo_pr"] = "https://github.com/o/main/pull/9"
        self.refused(*self.link())


class EfficiencyTest(PmCase):
    """`propose` files what the listener saved about a job; only the PM of a proposal's hub-lane board decides it."""

    def listener(self, **kw):
        state.update(self.state, listener=kw)

    def signal(self, jid, cause="slow:o/main:ops-builder:ci", at=1):
        return {"job_id": jid, "cause": cause, "evidence": "30 CI runs", "minutes": 12.5, "usd": 1.2, "at": at}

    def propose(self, jid, *more):
        return ("propose", "--job", jid, "--title", "Twice", "--why", WHY, *more)

    def test_the_numbers_and_the_cause_come_from_the_saved_signal(self):
        for board, jid in self.boards():
            self.listener(efficiency={"signals": {"a": self.signal(jid)}})
            self.assertIn("agent-improvement", self.done(*self.propose(jid), board=board))
            body = [a for a in self.hub.sent if a[0] == "propose_efficiency"][-1][1][0]
            self.assertEqual((body["cause"], body["excess_minutes"], body["excess_usd"], body["board_id"]),
                             ("slow:o/main:ops-builder:ci", 12.5, 1.2, "agent-improvement"))
            self.assertEqual(body["evidence"], "30 CI runs\nCause found by the project manager: " + WHY)
            self.assertIn(WHY, self.log(board)[-1])

    def test_the_board_of_a_repeat_and_a_named_one(self):
        jid = self.in_project()
        self.listener(efficiency={"signals": {"a": self.signal(jid, "repeat:0123456789ab")}})
        self.done(*self.propose(jid))
        self.assertEqual(self.w.proposals[0]["board_id"], "hub-fixes")
        self.w.proposals.clear()
        self.done(*self.propose(jid, "--board", "agent-improvement"))
        self.assertEqual(self.w.proposals[0]["board_id"], "agent-improvement")

    def test_the_signal_of_the_running_event_is_filed(self):
        jid = self.in_project()
        signals = {"pm:a": self.signal(jid, at=1), "pm:b": self.signal(jid, "repeat:0123456789ab", at=2)}
        self.listener(efficiency={"signals": signals}, aux={"x:pm": {"role": "pm", "board": self.pid, "key": "pm:a"}})
        self.done(*self.propose(jid))
        self.listener(efficiency={"signals": signals})
        self.done(*self.propose(jid))
        self.assertEqual([p["cause"].split(":")[0] for p in self.w.proposals], ["slow", "repeat"])

    def test_propose_is_refused_without_a_signal_or_on_another_boards_job(self):
        jid, other = self.in_project(), self.on_board()
        self.assertIn("no slow or repeat signal", self.refused(*self.propose(jid)))
        self.listener(efficiency={"signals": {"a": self.signal(other)}})
        self.refused(*self.propose(jid))
        self.assertIn("not a job of this board", self.refused(*self.propose(other)))

    def proposed(self, board="agent-improvement"):
        """An open proposal the hub lane's listener has read, and the event job of that board."""
        self.hub = Recorder(self.w.device("h1", "hub"))
        self.w.proposals.append({"id": "e1", "cause": "slow:x", "board_id": board, "title": "T", "state": "open", "evidence": []})
        self.listener(efficiency={"proposals": {"e1": board}})
        return self.w.create_job("hub", "o/kit", "Tune", "p", board_id=board, state="building", drive="auto")

    def decide(self, *how):
        return ("decide", "--proposal", "e1", "--why", WHY, *how)

    def test_accept_names_the_fix_job(self):
        event = self.proposed()
        self.done(*self.new_job(fault="proposal:e1"), board="agent-improvement", job=event)
        fix = next(j["id"] for j in self.w.jobs.values() if j["title"] == "Fix the parser")
        self.done(*self.decide("--accept", "--fix-job", fix), board="agent-improvement", job=event)
        self.assertEqual((self.w.proposals[0]["state"], self.w.proposals[0]["fix_job_id"]), ("accepted", fix))
        self.assertIn(WHY, self.w.board_log("agent-improvement")[-1])

    def test_only_the_pm_of_the_proposals_board_decides(self):
        event = self.proposed(board="hub-fixes")
        fix = self.w.create_job("hub", "o/kit", "Tune", "p", board_id="agent-improvement", state="building")
        self.assertIn("board", self.refused(*self.decide("--dismiss"), board="agent-improvement", job=fix))
        self.hub = Recorder(self.w.device("d1", "work"))
        for board, _ in self.boards():
            self.refused(*self.decide("--dismiss"), board=board)
        self.assertEqual(self.w.proposals[0]["state"], "open")
        self.hub = Recorder(self.w.device("h1", "hub"))
        self.done(*self.decide("--dismiss"), board="hub-fixes", job=event)

    def test_accept_needs_the_fix_job_and_dismiss_takes_none(self):
        event = self.proposed()
        for how in (("--accept",), ("--dismiss", "--fix-job", event)):
            self.assertIn("--fix-job", self.refused(*self.decide(*how), board="agent-improvement", job=event))
