"""PM limits: what the project manager of an AI-managed project may do without asking. The planner drafts the list from
the lane's context files (their text stays on this machine), opsctl checks every manager action against it."""
import io
import json
import os
import unittest
from unittest import mock

from opsctl import limits, managed, projectcli, rules, searchcap
from opsctl.agents import data_block
from opsctl.listen.project_scribe import PROJECT_EVERY
from tests.fakes import FakeHandle, tmpdir
from tests.memhub3 import World
from tests.test_listener import Case

ASK = ("money", "delete_data", "secrets", "publish", "goal", "other_lane")
ALLOW = ("answer", "approve", "priority", "retry", "restart", "new_job", "sections", "doc", "search_limit", "clear_flag")
MARK = "## PM limits"
MARKER = "The purple heron signs every invoice before Tuesday lunch."


class Recorder:
    """A hub that writes down every call with everything it was given."""

    def __init__(self, hub):
        self.hub, self.sent = hub, []

    def __getattr__(self, name):
        real = getattr(self.hub, name)

        def call(*a, **kw):
            self.sent.append((name, a, kw))
            return real(*a, **kw)
        return call if callable(real) else real

    def writes(self):
        return [c for c in self.sent if c[0] not in ("job", "get_project")]


class PlannerPromptTest(Case):
    def setUp(self):
        super().setUp()
        self.logs = []
        self.L = self.make(log=self.logs.append, env={
            "PATH": "/bin", "OPSCTL_SETTINGS": os.path.join(self.tmp.name, "conf", "settings.json")})

    def context(self, name, text):
        d = os.path.join(self.tmp.name, "conf", "context")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write(text)

    def plan(self, mode="managed", role="plan", **handle):
        pid = self.w.create_project("personal", "Big", ["me/app"], doc="d", doc_version=1)
        if mode:
            self.w.projects[pid]["mode"] = mode
        jid = self.qualifying(project_id=pid, project_role=role)
        self.launcher.add(FakeHandle(**dict({"ticks": 10 ** 6, "pid": 1}, **handle)))
        return jid

    def prompt(self, i=0):
        return self.launcher.launched[i][0].stdin

    def test_the_planner_gets_the_context_text_as_data_with_the_keys_and_the_command(self):
        self.context("limits.md", MARKER)
        self.plan()
        self.run_for(5)
        text = self.prompt()
        self.assertEqual(text.count(MARK), 1)
        self.assertIn(data_block("context:limits.md", MARKER), text)
        self.assertIn("opsctl project put-limits --file", text)
        self.assertIn("your own words", text)
        for key in ASK + ALLOW:
            self.assertIn("`%s`" % key, text)
        self.assertEqual(self.launcher.launched[0][1]["OPSCTL_SETTINGS"], self.L.env["OPSCTL_SETTINGS"])

    def test_a_lane_without_a_folder_gets_the_defaults(self):
        self.plan()
        self.run_for(5)
        section = self.prompt().split(MARK)[1]
        self.assertIn("no context files", section)
        self.assertIn('store the draft `{"rules": {}}`', section)
        self.assertIn("opsctl project put-limits --file", section)
        self.assertNotIn("store no list", section)
        ask, allow = [next(l for l in section.splitlines() if l.startswith("- `%s`" % word)) for word in ("ask", "allow")]
        for key in ASK:
            self.assertIn("`%s`" % key, ask)
        for key in ALLOW:
            self.assertIn("`%s`" % key, allow)

    def test_a_resumed_planner_gets_the_instructions_without_the_file_text(self):
        self.context("limits.md", MARKER)
        jid = self.plan()
        job = self.w.view(self.w.jobs[jid])
        rule, _, _ = managed.additions(self.L, "qualifier", job, self.w.now, resumed=True)
        self.assertIn("opsctl project put-limits --file", rule)
        self.assertNotIn(MARKER, rule)
        self.launcher.launched.clear()
        self.L.launch(jid, "qualifier", job, self.w.now, resume="11111111-1111-4111-8111-111111111111", text="Go on.")
        self.assertIn(MARK, self.prompt())
        self.assertNotIn(MARKER, self.prompt())

    def test_only_a_managed_plan_job_gets_the_section(self):
        self.context("limits.md", MARKER)
        for mode, role in (("classic", "plan"), (None, "plan"), ("managed", "section"), ("managed", "change")):
            with self.subTest(mode=mode, role=role):
                self.launcher.launched.clear()
                self.plan(mode, role)
                self.run_for(5)
                self.assertNotIn(MARK, self.prompt())
                self.assertNotIn(MARKER, self.prompt())
                self.tearDown()
                self.setUp()
                self.context("limits.md", MARKER)

    def test_the_file_text_reaches_no_hub_call_and_no_log(self):
        self.context("limits.md", MARKER)
        self.hub = Recorder(self.hub)
        self.L = self.make(log=self.logs.append, env=self.L.env)
        self.plan()
        self.run_for(60)
        self.assertIn(MARKER, self.prompt())
        self.assertNotIn("purple heron", repr(self.hub.sent) + repr(self.logs))


class PutLimitsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.w = World()
        self.pid = self.w.create_project("work", "Big", ["o/main"], doc="v1", doc_version=1)
        self.w.projects[self.pid].update(mode="managed", limits=None, limits_draft=None)
        self.hub = Recorder(self.w.device("d1", "work"))
        self.jobs = {r: self.w.create_job("work", "o/main", r, "p", project_id=self.pid, project_role=r)
                     for r in ("plan", "section", "change")}
        self.context = os.path.join(self.tmp.name, "context")
        os.mkdir(self.context)

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def put(self, body, role="qualifier", job="plan"):
        f = self.write(os.path.join(self.tmp.name, "in.json"), body if isinstance(body, str) else json.dumps(body))
        out = io.StringIO()
        env = {"OPSCTL_ROLE": role, "OPSCTL_JOB_ID": self.jobs[job],
               "OPSCTL_SETTINGS": os.path.join(self.tmp.name, "settings.json")}
        rc = projectcli.main(["put-limits", "--file", f], env=env, hub=self.hub, out=out)
        return rc, out.getvalue()

    def draft(self):
        return self.w.projects[self.pid]["limits_draft"]

    def test_the_planner_stores_the_rules_and_notes_and_nothing_else(self):
        self.write(os.path.join(self.context, "limits.md"), MARKER)
        body = {"rules": {"new_job": "ask", "money": "ask"}, "notes": [" Bills go past the owner first. "]}
        rc, out = self.put(body)
        self.assertEqual(rc, 0, out)
        want = {"rules": body["rules"], "notes": ["Bills go past the owner first."]}
        self.assertEqual(self.draft(), want)
        self.assertEqual(self.hub.writes(), [("put_project_limits", (self.pid, want), {})])
        self.assertNotIn("purple heron", repr(self.hub.sent))

    def test_rules_or_notes_alone_are_a_list(self):
        for body in ({"rules": {"doc": "ask"}}, {"notes": ["Ask first."]}):
            rc, out = self.put(body)
            self.assertEqual((rc, self.draft()), (0, {"rules": body.get("rules", {}), "notes": body.get("notes", [])}), out)

    def test_a_note_copied_from_a_context_file_is_refused_without_its_text(self):
        self.write(os.path.join(self.context, "limits.md"), "# Rules\n- No deploys!\n" + MARKER + "\n")
        for note in ("no DEPLOYS", "So the Purple, heron signs every invoice; always.",
                     "Lunch: heron signs every invoice, before Tuesday"):
            with self.subTest(note=note):
                rc, out = self.put({"notes": ["Ask about new tools.", note]})
                self.assertEqual(rc, 2, out)
                self.assertIn("note 2", out)
                for word in ("heron", "deploys", "invoice", "Tuesday"):
                    self.assertNotIn(word.lower(), out.lower())
        self.assertEqual(self.hub.writes(), [])

    def test_a_numbered_line_is_a_copy_without_its_number_too(self):
        self.write(os.path.join(self.context, "limits.md"), "1. No deploys on Friday\n  2) - [x] Ask Ann\n\n3.\n")
        for note in ("No deploys on Friday", "1. No deploys on Friday", "ask ann", "7. No deploys on Friday", "- [ ] ask Ann"):
            self.assertEqual(self.put({"notes": [note]})[0], 2, note)

    def test_a_run_of_six_words_over_a_line_break_is_a_copy_and_five_are_not(self):
        self.write(os.path.join(self.context, "limits.md"), "one two three\nfour five six seven")
        self.assertEqual(self.put({"notes": ["one two three four five six"]})[0], 2)
        self.assertEqual(self.put({"notes": ["one two three four five, then ask"]})[0], 0)

    def test_an_unreadable_context_file_is_refused_because_the_notes_cannot_be_checked(self):
        with mock.patch("opsctl.config.context_files", return_value=[os.path.join(self.context, "gone.md")]):
            rc, out = self.put({"notes": ["Ask first."]})
        self.assertEqual((rc, self.hub.writes()), (2, []), out)
        self.assertIn("gone.md", out)

    def test_a_bad_list_is_refused_without_repeating_it(self):
        bad = ("no json heron", [], {}, {"heron": 1}, {"rules": []}, {"rules": {"heron": "ask"}}, {"rules": {"money": "heron"}},
               {"rules": {"money": ["heron"]}}, {"notes": "heron"}, {"notes": [7]}, {"notes": ["  "]},
               {"notes": ["heron " * 40]}, {"notes": ["heron"] * 11})
        for body in bad:
            with self.subTest(body=body):
                rc, out = self.put(body)
                self.assertEqual(rc, 2, out)
                self.assertNotIn("heron", out)
        self.assertEqual(self.hub.writes(), [])

    def test_only_the_planner_of_a_managed_project_may(self):
        for role, job in (("manager", "plan"), ("scribe", "plan"), ("qualifier", "section"), ("qualifier", "change"),
                          ("builder", "change")):
            rc, out = self.put({"rules": {"money": "allow"}}, role, job)
            self.assertEqual(rc, 2, (role, job, out))
        for mode in ("classic", None):
            self.w.projects[self.pid]["mode"] = mode
            rc, out = self.put({"rules": {"money": "allow"}})
            self.assertEqual(rc, 2, out)
            self.assertIn("managed", out)
        self.assertEqual((self.hub.writes(), self.draft()), ([], None))

    def test_a_draft_that_keeps_every_default_is_stored(self):
        rc, out = self.put({"rules": {}})
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.draft(), {"rules": {}, "notes": []})

    def goal(self, text="People find a date in one look.", role="qualifier", job="plan"):
        out = io.StringIO()
        rc = projectcli.main(["put-goal", "--text", text], env={"OPSCTL_ROLE": role, "OPSCTL_JOB_ID": self.jobs[job]},
                             hub=self.hub, out=out)
        return rc, out.getvalue()

    def test_the_planner_stores_the_goal(self):
        rc, out = self.goal()
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hub.writes(), [("put_project_goal", (self.pid, "People find a date in one look."), {})])
        self.assertEqual(self.w.projects[self.pid]["goal"], "People find a date in one look.")

    def test_only_the_planner_of_a_managed_project_stores_the_goal(self):
        for role, job in (("manager", "plan"), ("pm", "plan"), ("scribe", "plan"), ("qualifier", "section"),
                          ("qualifier", "change"), ("builder", "change")):
            self.assertEqual(self.goal(role=role, job=job)[0], 2, (role, job))
        for mode in ("classic", None):
            self.w.projects[self.pid]["mode"] = mode
            rc, out = self.goal()
            self.assertEqual(rc, 2, out)
            self.assertIn("managed", out)
        self.assertEqual(self.hub.writes(), [])

    def test_a_started_project_keeps_its_goal(self):
        self.w.projects[self.pid]["state"] = "active"
        rc, out = self.goal()
        self.assertEqual(rc, 1, out)
        self.assertIn("only while the project is planning", out)

    def test_a_hub_without_the_fields_is_named_too_old(self):
        del self.w.projects[self.pid]["limits_draft"]
        rc, out = self.put({"rules": {"money": "ask"}})
        self.assertEqual((rc, self.hub.writes()), (2, []))
        self.assertIn("hub too old for put-limits (needs contract v3.108)", out)


SECTIONS = [{"key": "a", "title": "Parser", "summary": "Read the date", "repo": "o/main"},
            {"key": "b", "title": "Page", "summary": "Show the date", "repo": "o/main"}]
DOC = "# Big\n\n## Goal\nDates are right.\n\n```\n## Goal\n```\n\n## Notes\nnone\n"
FIX = "Fix the failing date test in the parser"


class ManagerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.w = World()
        self.pid = self.w.create_project("work", "Big", ["o/main", "o/side"], doc=DOC, doc_version=1, state="active",
                                         sections=SECTIONS)
        self.p = self.w.projects[self.pid]
        self.p.update(mode="managed", drive="auto", limits=None, limits_draft=None)
        self.hub = Recorder(self.w.device("d1", "work"))
        self.plan = self.job("plan")
        self.failed = self.job("section", section_key="a", state="failed")
        self.p["sections"][0]["job_id"] = self.failed
        self.section = self.job("section", section_key="b", state="building")
        self.p["sections"][1]["job_id"] = self.section

    def job(self, role, **kw):
        return self.w.create_job("work", "o/main", role, "p", project_id=self.pid, project_role=role, **kw)

    def file(self, text):
        f = os.path.join(self.tmp.name, "in-%d" % len(os.listdir(self.tmp.name)))
        with open(f, "w") as fh:
            fh.write(text)
        return f

    def run_(self, *argv, role="manager"):
        out = io.StringIO()
        env = {"OPSCTL_ROLE": role, "OPSCTL_JOB_ID": self.plan, "OPSCTL_STATE_DIR": os.path.join(self.tmp.name, "state")}
        rc = projectcli.main(list(argv), env=env, hub=self.hub, out=out)
        return rc, out.getvalue()

    def question(self, text="which port?"):
        qid = "q%d" % (len(self.w.questions) + 1)
        self.w.questions.append({"id": qid, "job_id": self.section, "text": text, "answer": None, "answered_at": None,
                                 "audience": "steven", "answered_by": None})
        return qid

    def new_job(self, prompt=FIX, *more, title="Fix the parser"):
        return ("new-job", "--fault", "stuck:x", "--title", title, "--prompt-file", self.file(prompt), "--priority", "2", *more)

    def answer(self, text="8080", question="which port?"):
        return "answer", "--question", self.question(question), "--text", text

    def sections(self, *more, **b):
        """put-sections with section b changed and `more` added."""
        cur = [SECTIONS[0], dict(SECTIONS[1], **b), *more]
        return "put-sections", "--file", self.file(json.dumps(cur)), "--estimate", "L", "--estimate-reason", "like it"

    def doc(self, text):
        return "put-doc", "--file", self.file(text), "--base-version", "1"

    def flags(self):
        return [(f["job_id"], f["reason"]) for f in self.w.flags if f["kind"] == "helpmee" and f["cleared_at"] is None]

    def posted(self):
        return [c["text"] for c in self.p["changes"]]

    def limits(self, **rules_):
        self.p["limits"] = {"version": 4, "rules": rules_, "notes": []}

    def assert_stopped(self, argv, action, key, version="defaults", job=None):
        self.hub.sent.clear()
        rc, out = self.run_(*argv)
        self.assertEqual(rc, 2, out)
        want = "PM limit: %s needs the owner: %s (%s), limits version %s" % (action, key, limits.KEYS[key][1], version)
        self.assertEqual(self.flags(), [(job or self.plan, want)])
        self.assertEqual([c[0] for c in self.hub.writes()], ["set_flag", "add_project_change"])
        self.assertEqual(len(self.posted()), 1)
        self.assertTrue(self.posted()[0].startswith("manager: " + want), self.posted())
        self.assertIn(want, out)

    def assert_done(self, argv, write):
        self.hub.sent.clear()
        rc, out = self.run_(*argv)
        self.assertEqual(rc, 0, out)
        if write:
            self.assertIn(write, [c[0] for c in self.hub.writes()])
        self.assertEqual(self.flags(), [])


class AskTest(ManagerCase):
    """One test per default `ask` key: nothing is carried out, one HELPMEE names the action and the limit."""

    def test_money(self):
        self.assert_stopped(self.new_job("Pay for the pro plan and use it"), "new-job", "money")

    def test_delete_data(self):
        self.p["sections"][1]["job_id"] = None  # not started, so the manager may change it
        self.assert_stopped(self.sections(summary="Drop the old orders table"), "put-sections", "delete_data")

    def test_secrets(self):
        self.assert_stopped(self.answer("Use the API key of the other app"), "answer", "secrets", job=self.section)

    def test_publish(self):
        self.assert_stopped(self.new_job(title="Publish the release notes"), "new-job", "publish")

    def test_goal(self):
        for new in (DOC.replace("Dates are right.", "Times are right."), DOC.replace("## Goal\nDates", "## Aim\nDates")):
            with self.subTest(new=new):
                self.assert_stopped(self.doc(new), "put-doc", "goal")
            self.tearDown()
            self.setUp()

    def test_goal_by_text(self):
        self.assert_stopped(self.new_job("Change the scope of the project to times"), "new-job", "goal")

    def test_other_lane(self):
        self.assert_stopped(self.new_job(FIX, "--repo", "o/else"), "new-job", "other_lane")

    def test_other_lane_by_a_related_repo_or_a_section(self):
        for argv, action in ((self.new_job(FIX, "--related-repo", "o/else"), "new-job"),
                             (self.sections({"key": "c", "title": "C", "summary": "c", "repo": "o/else", "priority": 2}), "put-sections"),
                             (self.sections({"key": "c", "title": "C", "summary": "c", "repo": "o/main", "priority": 2,
                                             "related_repos": ["o/else"]}), "put-sections")):
            with self.subTest(argv=argv):
                self.assert_stopped(argv, action, "other_lane")
            for f in self.w.flags:
                f["cleared_at"] = 1
            self.p["changes"].clear()


class AllowTest(ManagerCase):
    """One test per default `allow` key that has a command: done by default, stopped when the owner's list says ask."""

    def check(self, argv, action, key, write, job=None):
        self.limits(**{key: "ask"})
        self.assert_stopped(argv, action, key, "4", job)
        self.w.flags.clear()
        self.p["changes"].clear()
        self.p["limits"] = None
        self.assert_done(argv, write)

    def test_answer(self):
        self.check(self.answer(), "answer", "answer", "answer", job=self.section)

    def test_retry(self):
        self.check(("retry", "--key", "a", "--text", "the runner was down"), "retry", "retry", "retry_project_section")

    def test_new_job(self):
        self.check(self.new_job(FIX, "--repo", "O/Main", "--related-repo", "o/side"), "new-job", "new_job", "create_project_job")

    def test_sections(self):
        self.check(self.sections({"key": "c", "title": "C", "summary": "c", "repo": "o/side", "priority": 2}), "put-sections", "sections",
                   "put_project_sections")

    def test_doc(self):
        self.check(self.doc(DOC.replace("none", "Use the parser of a.\n### Goal of a\nx")), "put-doc", "doc", "put_project_doc")

    def test_search_limit(self):
        argv = ("search-limit", "--job", self.section, "--limit", "20")
        self.limits(search_limit="ask")
        with mock.patch.object(searchcap, "set_limit") as raised:
            self.assert_stopped(argv, "search-limit", "search_limit", "4")
        raised.assert_not_called()
        self.w.flags.clear()
        self.p["limits"] = None
        self.assert_done(argv, "add_project_change")

    def test_clear_flag(self):
        self.w._set_flag(self.section, "devops", "gh auth", "device:d1")
        self.limits(clear_flag="ask")
        argv = ("clear-flag", "--job", self.section, "--kind", "devops")
        self.assert_stopped(argv, "clear-flag", "clear_flag", "4")
        self.assertTrue(self.w.active_flag(self.section, "devops"))
        self.w.flags[:] = [f for f in self.w.flags if f["kind"] == "devops"]
        self.p["limits"] = None
        self.assert_done(argv, "clear_flag")


class CheckTest(ManagerCase):
    def test_ordinary_fix_prompts_pass(self):
        for prompt in (FIX, "The CI build is red on main since the last merge. Find the cause and repair it, test first.",
                       "The page shows yesterday's date after midnight. Use the reader's time zone and add a test."):
            with self.subTest(prompt=prompt):
                self.assert_done(self.new_job(prompt), "create_project_job")
                self.w.jobs = {k: j for k, j in self.w.jobs.items() if j.get("project_role") != "change"}

    def test_an_allowed_key_does_not_hide_a_second_one_in_the_same_text(self):
        self.limits(money="allow")
        self.assert_done(self.new_job("Pay for the pro plan"), "create_project_job")
        self.p["changes"].clear()
        self.assert_stopped(self.new_job("Pay for the pro plan and publish the notes"), "new-job", "publish", "4")

    def test_todays_refusals_hold_where_the_list_says_allow(self):
        self.limits(**{k: "allow" for k in limits.KEYS})
        for text in ("please pay for the API plan with the credit card", "NEW REPO o/new", "ART DIRECTION (round 1): Which look?",
                     "NOT ACHIEVED: no result"):
            self.assertEqual(self.run_(*self.answer("yes", text))[0], 2, text)
        self.p["drive"] = "plan"
        self.assertEqual(self.run_(*self.answer())[0], 2)
        self.assertEqual(self.run_(*self.sections({"key": "c", "title": "C", "summary": "c", "repo": "o/main"}))[0], 2)
        self.p["drive"] = "auto"
        self.p["sections"][0]["tries"] = projectcli.MAX_TRIES
        self.assertEqual(self.run_("retry", "--key", "a", "--text", "again")[0], 2)
        self.assertEqual((self.hub.writes(), self.flags()), ([], []))

    def test_a_not_achieved_question_stays_stevens_and_raises_no_flag(self):
        self.limits(answer="ask")
        self.assertEqual(self.run_(*self.answer("yes", "NOT ACHIEVED: no result"))[0], 2)
        self.assertEqual(self.hub.writes(), [])

    def test_a_repeated_attempt_leaves_one_helpmee_and_one_change(self):
        argv = self.new_job("Pay for the pro plan")
        for _ in range(3):
            self.assertEqual(self.run_(*argv)[0], 2)
        self.assertEqual((len(self.flags()), len(self.posted())), (1, 1))
        self.assertEqual([c[0] for c in self.hub.writes()], ["set_flag", "add_project_change"])

    def test_another_open_helpmee_stays_and_the_change_is_still_posted(self):
        self.w._set_flag(self.plan, "helpmee", "the lane is out of disk", "device:d1")
        self.assertEqual(self.run_(*self.new_job("Pay for the pro plan"))[0], 2)
        self.assertEqual(self.flags(), [(self.plan, "the lane is out of disk")])
        self.assertEqual([c[0] for c in self.hub.writes()], ["add_project_change"])

    def test_a_list_opsctl_cannot_read_stops_everything(self):
        good = {"version": 4, "rules": {}, "notes": []}
        for bad in ("text", [], {}, dict(good, rules={"new_job": "maybe"}), dict(good, rules={"rockets": "allow"}),
                    dict(good, extra=1), dict(good, version="4"), {"rules": {}, "notes": []}):
            with self.subTest(limits=bad):
                self.p["limits"] = bad
                self.assert_stopped(self.new_job(), "new-job", "new_job", "unreadable")
                self.w.flags.clear()
                self.p["changes"].clear()

    def test_a_note_without_words_the_owner_stored_stops_nothing(self):
        self.p["limits"] = {"version": 2, "rules": {}, "notes": ["!?"]}
        self.assert_done(self.new_job(), "create_project_job")

    def test_a_heading_in_a_code_fence_does_not_end_the_goal(self):
        self.p["doc"] = "## Goal\n```\n## x\n```\nDates are right.\n## Notes\nnone\n"
        self.assert_stopped(self.doc(self.p["doc"].replace("Dates", "Times")), "put-doc", "goal")

    def test_a_hub_without_limits_uses_the_defaults(self):
        del self.p["limits"], self.p["limits_draft"]
        self.assert_done(self.new_job(), "create_project_job")
        self.p["changes"].clear()
        self.assert_stopped(self.new_job("Pay for the pro plan"), "new-job", "money")

    def test_the_draft_the_owner_has_not_approved_counts_for_nothing(self):
        self.p["limits_draft"] = {"rules": {"money": "allow"}, "notes": []}
        self.assert_stopped(self.new_job("Pay for the pro plan"), "new-job", "money")

    def test_an_unknown_mode_is_held_to_the_limits(self):
        self.p["mode"] = "other"
        self.assert_stopped(self.new_job("Pay for the pro plan"), "new-job", "money")

    def test_a_failed_project_read_carries_nothing_out(self):
        broken = mock.Mock(side_effect=projectcli.HubError("503 down"))
        for argv in (self.new_job(), self.doc("x"), self.answer(), self.sections(),
                     ("retry", "--key", "a", "--text", "x"), ("clear-flag", "--job", self.section, "--kind", "devops"),
                     ("search-limit", "--job", self.section, "--limit", "20")):
            with mock.patch.object(self.hub.hub, "get_project", broken):
                self.assertEqual(self.run_(*argv)[0], 1, argv)
        self.assertEqual(self.hub.writes(), [])

    def test_a_classic_projects_manager_writes_what_it_wrote_before(self):
        for mode in ("classic", None):
            with self.subTest(mode=mode):
                self.p["mode"] = mode
                self.limits(new_job="ask", doc="ask")
                self.hub.sent.clear()
                self.assertEqual(self.run_(*self.new_job("Pay for the pro plan", "--repo", "o/else"))[0], 0)
                self.assertEqual(self.run_("put-doc", "--file", self.file("new"), "--base-version", str(self.p["doc_version"]))[0], 0)
                self.assertEqual([c[0] for c in self.hub.writes()],
                                 ["create_project_job", "add_project_change", "put_project_doc"])
                self.assertEqual(self.flags(), [])
                self.w.jobs = {k: j for k, j in self.w.jobs.items() if j.get("project_role") != "change"}

    def test_the_planner_is_not_held_to_the_pm_limits(self):
        rc, out = self.run_(*self.doc("# New\n\n## Goal\nOther."), role="qualifier")
        self.assertEqual((rc, self.flags()), (0, []), out)

    def test_every_owner_rule_but_a_new_repo_has_a_limit(self):
        self.assertEqual({why for why, _ in rules.RULES} - set(limits.RULE_KEYS), {"creating a GitHub repo"})
        self.assertLessEqual(set(limits.RULE_KEYS.values()), set(ASK))

    def test_the_defaults_are_the_agreed_ones(self):
        self.assertEqual({k: d for k, (d, _) in limits.KEYS.items()}, dict({k: "ask" for k in ASK}, **{k: "allow" for k in ALLOW}))


class FlagTest(Case):
    def test_the_manager_is_not_started_on_its_own_limit_flag(self):
        pid = self.w.create_project("personal", "Big", ["me/app"], state="active", sections=[
            {"key": "a", "title": "A", "summary": "do a", "repo": "me/app"}])
        self.w.projects[pid]["drive"] = "auto"
        self.w.create_job("personal", "me/app", "Plan", "p", project_id=pid, project_role="plan", state="done", drive="plan")
        jid = self.approved(project_id=pid, project_role="section", section_key="a", drive="auto")
        self.w.projects[pid]["sections"][0]["job_id"] = jid
        self.launcher.add(*[FakeHandle(ticks=10 ** 6, pid=100 + i) for i in range(5)])
        self.run_for(5)
        self.L._manager_start = lambda now: None  # the manager runs wait in manager_q
        self.w._set_flag(jid, "helpmee", "PM limit: answer needs the owner: money (spending money), limits version 1", "device:d1")
        self.run_for(PROJECT_EVERY + 5)
        self.assertEqual([k for k in self.L.manager_q if k.startswith("manager:helpmee:")], [])
        self.w.flags.clear()
        self.w._set_flag(jid, "helpmee", "cannot reach the staging db", "device:d1")
        self.run_for(PROJECT_EVERY + 5)
        self.assertEqual(len([k for k in self.L.manager_q if k.startswith("manager:helpmee:")]), 1)


del Case  # the base class: not run on its own
