"""PM limits: what the project manager of an AI-managed project may do without asking. The planner drafts the list from
the lane's context files (their text stays on this machine), opsctl checks every manager action against it."""
import io
import json
import os
import unittest
from unittest import mock

from opsctl import managed, projectcli
from opsctl.agents import data_block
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
               {"rules": {"money": ["heron"]}}, {"notes": "heron"}, {"notes": [7]}, {"notes": ["  "]}, {"notes": ["!?"]},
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

    def test_a_hub_without_the_fields_is_named_too_old(self):
        del self.w.projects[self.pid]["limits_draft"]
        rc, out = self.put({"rules": {"money": "ask"}})
        self.assertEqual((rc, self.hub.writes()), (2, []))
        self.assertIn("hub too old for put-limits (needs contract v3.108)", out)


del Case  # the base class: not run on its own
