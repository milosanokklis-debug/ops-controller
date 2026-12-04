"""Hub v3.27 project calls: the CliHub paths and bodies, and the memhub3 project routes the listener tests use."""
import json
import unittest

from opsctl import hub as hubmod
from opsctl.hub import HubError
from tests.fakes import FakeHubCli, tmpdir
from tests.memhub3 import World


class CliProjectCalls(unittest.TestCase):
    def setUp(self):
        self.tmp = tmpdir()
        self.fake = FakeHubCli(self.tmp.name)
        self.hub = hubmod.CliHub(cli="ops-hub", env=self.fake.env)

    def tearDown(self):
        self.tmp.cleanup()

    def sent(self):
        return [(c[1], c[2], json.loads(c[3]) if len(c) > 3 else None) for c in self.fake.calls()]

    def test_paths_and_bodies(self):
        self.fake.respond("GET", "/projects/p%2F1", [200, {"id": "p/1", "doc_version": 2}])
        self.assertEqual(self.hub.get_project("p/1")["doc_version"], 2)
        self.hub.list_projects(state="active")
        self.hub.put_project_doc("p/1", "# Doc", base_version=2, note="n")
        self.hub.put_project_sections("p/1", [{"key": "a"}])
        self.hub.add_project_change("p/1", "job", "merged", job_id="j1", section_key="a")
        self.assertEqual(self.sent(), [
            ("GET", "/projects/p%2F1", None),
            ("GET", "/projects?state=active", None),
            ("PUT", "/projects/p%2F1/doc", {"doc": "# Doc", "base_version": 2, "note": "n"}),
            ("PUT", "/projects/p%2F1/sections", {"sections": [{"key": "a"}]}),
            ("POST", "/projects/p%2F1/changes", {"kind": "job", "text": "merged", "job_id": "j1", "section_key": "a"}),
        ])

    def test_put_sections_sends_the_estimate_only_when_given(self):
        est = {"bucket": "M", "reason": "r", "basis_job_ids": [], "low_confidence": False}
        self.hub.put_project_sections("p1", [{"key": "a"}], estimate=est)
        self.hub.put_project_sections("p1", [{"key": "a"}])
        self.assertEqual([b for _, _, b in self.sent()], [{"sections": [{"key": "a"}], "estimate": est}, {"sections": [{"key": "a"}]}])

    def test_stale_base_version_raises_version_conflict(self):
        self.fake.respond("PUT", "/projects/p1/doc", [409, {"error": "version_conflict"}])
        with self.assertRaises(HubError) as e:
            self.hub.put_project_doc("p1", "x", base_version=1)
        self.assertEqual((e.exception.status, e.exception.body["error"]), (409, "version_conflict"))


    def test_start_project_sections_posts_the_keys(self):
        self.hub.start_project_sections("p/1", ["a", "b"])
        self.assertEqual(self.sent(), [("POST", "/projects/p%2F1/sections/start", {"keys": ["a", "b"]})])


class MemhubProjects(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.pid = self.w.create_project("work", "Big", ["o/main"], doc="v2", doc_version=2)
        self.hub = self.w.device("d1", "work")

    def test_stale_base_version_is_409_version_conflict(self):
        with self.assertRaises(HubError) as e:
            self.hub.put_project_doc(self.pid, "new", base_version=1)
        self.assertEqual((e.exception.status, e.exception.body["error"]), (409, "version_conflict"))
        self.assertEqual(self.hub.get_project(self.pid)["doc"], "v2")

    def test_round_trip(self):
        p = self.hub.put_project_doc(self.pid, "v3", base_version=2, note="edit")
        self.assertEqual((p["doc"], p["doc_version"]), ("v3", 3))
        secs = [{"key": "a", "title": "A", "summary": "do a", "repo": "o/main"},
                {"key": "b", "title": "B", "summary": "do b", "repo": "o/main", "depends_on": ["a"]}]
        p = self.hub.put_project_sections(self.pid, secs)
        self.assertEqual([s["key"] for s in p["sections"]], ["a", "b"])
        self.hub.add_project_change(self.pid, "job", "merged", job_id="j9", section_key="a")
        got = self.hub.get_project(self.pid)
        self.assertEqual(got["changes"][-1], {"kind": "job", "text": "merged", "job_id": "j9", "section_key": "a"})
        self.assertEqual([p["id"] for p in self.hub.list_projects(state="planning")], [self.pid])
        self.assertEqual(self.hub.list_projects(state="active"), [])

    def test_other_lane_is_refused(self):
        with self.assertRaises(HubError) as e:
            self.w.device("d2", "personal").get_project(self.pid)
        self.assertEqual(e.exception.status, 403)


if __name__ == "__main__":
    unittest.main()
