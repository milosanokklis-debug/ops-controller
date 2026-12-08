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
        secs = [{"key": "a", "title": "A", "summary": "do a", "repo": "o/main"}]
        rc, out = self.run_("qualifier", self.plan, "put-sections", "--file", self.file(json.dumps(secs)), *EST)
        self.assertEqual(rc, 0, out)
        self.assertEqual([s["key"] for s in self.w.projects[self.pid]["sections"]], ["a"])

    def test_put_sections_requires_the_whole_projects_estimate_and_sends_it(self):
        secs = json.dumps([{"key": "a", "title": "A", "summary": "do a", "repo": "o/main"}])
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
        secs = json.dumps([{"key": "a", "title": "A", "summary": "do a", "repo": "o/main"}])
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

    def test_planner_adds_lists_and_stops_a_repeating_schedule(self):
        rc, out = self.run_("qualifier", self.plan, "schedule", "--daily", "09:00", "--weekday", "mon", "--title", "t",
                            "--prompt", "p")
        self.assertEqual(rc, 0, out)
        [sc] = self.w.projects[self.pid]["schedules"]
        self.assertEqual({k: sc[k] for k in ("cadence", "at_hhmm", "weekday", "title", "prompt")},
                         {"cadence": "weekly", "at_hhmm": "09:00", "weekday": "mon", "title": "t", "prompt": "p"})
        self.assertIn(sc["id"], out)
        rc, out = self.run_("qualifier", self.plan, "schedule", "--list")
        self.assertEqual((rc, json.loads(out)[0]["id"]), (0, sc["id"]), out)
        rc, out = self.run_("qualifier", self.plan, "schedule", "--stop", sc["id"])
        self.assertEqual(rc, 0, out)
        self.assertTrue(self.w.projects[self.pid]["schedules"][0]["ended_at"])

    def test_schedule_is_refused_off_the_plan_job_or_with_bad_usage(self):
        ok = ["--daily", "09:00", "--title", "t", "--prompt", "p"]
        for role, job, argv in (("qualifier", self.change, ok), ("scribe", self.plan, ok), ("qualifier", self.plan, []),
                                ("qualifier", self.plan, ["--daily", "9", "--title", "t", "--prompt", "p"]),
                                ("qualifier", self.plan, ["--list", "--stop", "s"])):
            rc, out = self.run_(role, job, "schedule", *argv)
            self.assertEqual(rc, 2, (role, argv, out))
        self.assertNotIn("schedules", self.w.projects[self.pid])

    def test_schedule_on_an_old_hub_says_the_hub_is_too_old(self):
        self.w.schedules = False
        rc, out = self.run_("qualifier", self.plan, "schedule", "--list")
        self.assertEqual(rc, 2, out)
        self.assertIn("hub too old for project schedules", out)

    def test_other_roles_jobs_and_ids_are_refused(self):
        for role, job, argv in (("builder", self.section, ["show"]), ("qualifier", self.plain, ["show"]),
                                ("scribe", self.plain, ["doc"]), (None, self.plan, ["show"]), ("qualifier", None, ["show"]),
                                ("qualifier", self.plan, ["show", self.other]), ("qualifier", self.plan, ["change", "--kind", "job", "--text", "x"])):
            rc, out = self.run_(role, job, *argv)
            self.assertEqual(rc, 2, (role, job, argv, out))


if __name__ == "__main__":
    unittest.main()
