"""Projects phase 2: the listener starts one project-scribe run per trigger: a merged section or change job, a failed
section of an active project, and an owner's sections edit on an active project. Memhub3 and a fake launcher."""
import os

from tests.fakes import FakeHandle
from tests.test_listener import Case, limit_log

PR = "https://github.com/me/app/pull/5"
SECS = [{"key": "a", "title": "A", "summary": "do a", "repo": "me/app"},
        {"key": "b", "title": "B", "summary": "do b", "repo": "me/app", "depends_on": ["a"]}]


class ScribeCase(Case):
    def setUp(self):
        super().setUp()
        self.pid = self.w.create_project("personal", "Big", ["me/app"], doc="d", doc_version=3, state="active",
                                         sections=SECS)
        self.plan = self.w.create_job("personal", "me/app", "Plan", "p", project_id=self.pid, project_role="plan",
                                      state="done")

    def section_job(self, key="a", state="review"):
        jid = self.w.create_job("personal", "me/app", "Sec", "p", project_id=self.pid, project_role="section",
                                section_key=key, state=state, pr_url=PR)
        for s in self.w.projects[self.pid]["sections"]:
            if s["key"] == key:
                s["job_id"] = jid
        return jid

    def scribes(self):
        return [(c, e) for c, e in self.launcher.launched if c.argv[c.argv.index("--agent") + 1] == "project-scribe"]

    def test_a_merged_section_job_starts_one_scribe(self):
        jid = self.section_job()
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=1), FakeHandle(ticks=5, rc=0, pid=2))
        job = dict(self.w.jobs[jid], state="done")
        self.L._merged(jid, job, self.w.now)
        runs = self.scribes()
        self.assertEqual(len(runs), 1)
        cmd, env = runs[0]
        self.assertEqual((env["OPSCTL_JOB_ID"], env["OPSCTL_ROLE"]), (jid, "scribe"))
        self.assertEqual(cmd.argv[cmd.argv.index("--model") + 1], "sonnet")
        self.assertIn(jid, cmd.stdin)
        self.assertIn("section a", cmd.stdin)
        self.assertIn(PR, cmd.stdin)
        self.L._merged(jid, job, self.w.now + 100)
        self.assertEqual(len(self.scribes()), 1)

    def test_a_merged_job_outside_a_project_starts_none(self):
        jid = self.w.create_job("personal", "me/app", "Plain", "p", state="done", pr_url=PR)
        self.L._merged(jid, self.w.jobs[jid], self.w.now)
        self.assertEqual(self.scribes(), [])

    def test_a_failed_section_starts_one_scribe(self):
        self.launcher.add(*[FakeHandle(ticks=5, rc=0, pid=10 + i) for i in range(3)])
        jid = self.section_job(state="failed")
        self.run_for(400)
        runs = self.scribes()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0][1]["OPSCTL_JOB_ID"], jid)
        self.assertIn("failed", runs[0][0].stdin)
        self.assertIn("section a", runs[0][0].stdin)

    def test_a_sections_edit_on_an_active_project_starts_one_scribe(self):
        self.launcher.add(*[FakeHandle(ticks=5, rc=0, pid=20 + i) for i in range(3)])
        self.run_for(200)
        self.assertEqual(self.scribes(), [], "the first look only records the sections")
        self.hub.put_project_sections(self.pid, SECS + [{"key": "c", "title": "C", "summary": "do c", "repo": "me/app"}])
        self.run_for(400, start=self.w.now + 200)
        runs = self.scribes()
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0][1]["OPSCTL_JOB_ID"], self.plan)
        self.assertIn("sections", runs[0][0].stdin)

    def test_a_planning_project_starts_none(self):
        self.w.projects[self.pid]["state"] = "planning"
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=30))
        self.section_job(state="failed")
        self.run_for(200)
        self.hub.put_project_sections(self.pid, SECS[:1])
        self.run_for(400, start=self.w.now + 200)
        self.assertEqual(self.scribes(), [])

    def test_a_scribe_stopped_by_the_usage_limit_runs_again_after_the_reset(self):
        jid = self.section_job()
        reset = self.w.now + 3600
        hit = FakeHandle(ticks=5, rc=1, pid=40)
        hit.out_path = limit_log(os.path.join(self.tmp.name, "logs", "40.json"), reset)
        self.launcher.add(hit, FakeHandle(ticks=5, rc=0, pid=41), FakeHandle(ticks=5, rc=0, pid=42))
        self.run_for(1)  # the listener has started (its first tick adopts the saved state)
        self.L._merged(jid, dict(self.w.jobs[jid], state="done"), self.w.now)
        self.run_for(100)
        self.assertEqual(len(self.scribes()), 1)
        self.run_for(reset + 300 - self.w.now)
        self.assertEqual(len(self.scribes()), 2, "the trigger runs again once the limit resets")
        self.run_for(400)
        self.assertEqual(len(self.scribes()), 2)


class StubHub:
    """GET /projects rows set by the test; get_project counted."""

    def __init__(self, project):
        self.project, self.rows, self.fetched = project, [], 0

    def list_projects(self, state=None):
        return self.rows

    def get_project(self, pid):
        self.fetched += 1
        return self.project


class SkipUnchangedTest(Case):
    """hub v3.34: the poll fetches a project only when its list row changed (or the hub sends no change_seq)."""

    def setUp(self):
        super().setUp()
        self.pid = self.w.create_project("personal", "Big", ["me/app"], doc="d", doc_version=3, state="active", sections=SECS)
        self.stub = StubHub(self.hub.get_project(self.pid))
        self.L.hub = self.stub
        self.t = self.w.now

    def row(self, **over):
        r = {"id": self.pid, "lane": "personal", "state": "active", "doc_version": 3, "updated_at": "2026-12-01T00:00:00Z",
             "change_seq": 7, "sections": {"total": 2, "done": 0, "active": 0, "failed": 0, "blocked": 0, "ready": 2, "skipped": 0}}
        r.update(over)
        return r

    def poll(self, row, gap=120):
        self.stub.rows = [row]
        self.t += gap
        self.L._scribe_projects(self.t)

    def test_AC_6_1_identical_rows_fetch_once(self):
        self.poll(self.row())
        self.poll(self.row())
        self.assertEqual(self.stub.fetched, 1)

    def test_AC_6_1_a_higher_change_seq_or_failed_count_fetches_again(self):
        self.poll(self.row())
        self.poll(self.row(change_seq=8))
        self.assertEqual(self.stub.fetched, 2)
        failed = self.row(change_seq=8)
        failed["sections"] = dict(failed["sections"], ready=1, failed=1)
        self.poll(failed)
        self.assertEqual(self.stub.fetched, 3)

    def test_AC_6_1_rows_without_change_seq_fetch_every_poll(self):
        old = self.row()
        del old["change_seq"]
        self.poll(old)
        self.poll(old)
        self.assertEqual(self.stub.fetched, 2)

    def test_AC_6_1_an_unchanged_row_is_fetched_again_after_30_minutes(self):
        self.poll(self.row())
        self.poll(self.row(), gap=1800)
        self.assertEqual(self.stub.fetched, 2)
