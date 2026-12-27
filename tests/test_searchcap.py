"""The web search limit of a managed job: the PreToolUse hook (opsctl/searchcap.py) counts, the project-manager raises."""
import io
import json
import os
import subprocess
import unittest

from tests.fakes import tmpdir
from tests.memhub3 import World

from opsctl import projectcli, state
try:
    from opsctl import searchcap
except ImportError:
    searchcap = None

EVENT = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "WebSearch", "tool_input": {"query": "x"}})


class SearchCapCase(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(searchcap, "opsctl.searchcap is missing")
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.state = self.tmp.name

    def start(self, job, **env):
        env = dict(os.environ, OPSCTL_JOB_ID=job, OPSCTL_STATE_DIR=self.state, **env)
        return subprocess.Popen(["sh", "-c", searchcap.COMMAND], env=env, text=True, cwd=self.state,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def search(self, job="j1", event=EVENT, **env):
        """(exit code, stderr) of the hook command as Claude Code runs it: a shell line with the event on stdin."""
        p = self.start(job, **env)
        err = p.communicate(event, timeout=60)[1]
        return p.returncode, err


class HookTest(SearchCapCase):
    def test_ten_searches_pass_and_the_11th_is_refused(self):
        self.assertEqual([self.search()[0] for _ in range(10)], [0] * 10)
        rc, err = self.search()
        self.assertEqual(rc, 2)
        self.assertIn("10", err)
        self.assertIn("opsctl research", err)
        self.assertEqual(self.search("j2")[0], 0)

    def test_20_parallel_searches_on_a_fresh_job_allow_exactly_10(self):
        ps = [self.start("j1") for _ in range(20)]
        for p in ps:
            p.stdin.write(EVENT)
            p.stdin.close()
        codes = [p.wait(timeout=60) for p in ps]
        for p in ps:
            p.stdout.close()
            p.stderr.close()
        self.assertEqual(sorted(codes), [0] * 10 + [2] * 10)

    def test_a_lock_held_by_a_stuck_process_refuses_the_search(self):
        with state.locked(os.path.join(self.state, "searches", "j1.json.lock")):
            self.assertEqual(self.search()[0], 2)
        self.assertEqual(self.search()[0], 0)

    def test_any_failure_refuses_the_search(self):
        os.makedirs(os.path.join(self.state, "searches"))
        with open(os.path.join(self.state, "searches", "broken.json"), "w") as f:
            f.write("{")
        for job, event, env in (("broken", EVENT, {}), ("j1", "not json", {}), ("../x", EVENT, {}), ("", EVENT, {}),
                                ("j1", EVENT, {"OPSCTL_STATE_DIR": "/proc/no-such-dir"}), ("j1", EVENT, {"PATH": "/nowhere"})):
            env = dict({"OPSCTL_STATE_DIR": self.state, "PATH": os.environ["PATH"]}, **env)
            p = subprocess.run(["/bin/sh", "-c", searchcap.COMMAND], input=event, text=True, capture_output=True,
                               timeout=60, env=dict(os.environ, OPSCTL_JOB_ID=job, **env))
            self.assertEqual(p.returncode, 2, (job, event, env, p.stderr))


class LimitTest(SearchCapCase):
    def setUp(self):
        super().setUp()
        self.w = World()
        self.pid = self.w.create_project("work", "Big", ["o/main"], doc="d", doc_version=1)
        self.other = self.w.create_project("work", "Other", ["o/main"], doc="d", doc_version=1)
        job = lambda pid, role: self.w.create_job("work", "o/main", role, "p", project_id=pid, project_role=role)
        self.plan, self.section = job(self.pid, "plan"), job(self.pid, "section")
        self.foreign = job(self.other, "section")

    def limit(self, job, n, role="manager", own=None):
        out = io.StringIO()
        env = {"OPSCTL_ROLE": role, "OPSCTL_JOB_ID": own or self.plan, "OPSCTL_STATE_DIR": self.state}
        rc = projectcli.main(["search-limit", "--job", job, "--limit", str(n)], env=env,
                             hub=self.w.device("d1", "work"), out=out)
        return rc, out.getvalue()

    def test_after_the_manager_raises_the_limit_to_12_the_13th_is_refused(self):
        for _ in range(11):
            self.search(self.section)
        rc, out = self.limit(self.section, 12)
        self.assertEqual(rc, 0, out)
        self.assertEqual([self.search(self.section)[0] for _ in range(3)], [0, 0, 2])
        self.assertIn("12", self.w.projects[self.pid]["changes"][-1]["text"])

    def test_a_limit_set_before_the_first_search_counts(self):
        self.assertEqual(self.limit(self.section, 11)[0], 0)
        self.assertEqual([self.search(self.section)[0] for _ in range(12)], [0] * 11 + [2])

    def test_an_unreadable_count_is_refused_by_name(self):
        os.makedirs(os.path.join(self.state, "searches"))
        p = os.path.join(self.state, "searches", self.section + ".json")
        with open(p, "w") as f:
            f.write("{")
        rc, out = self.limit(self.section, 12)
        self.assertEqual(rc, 2)
        self.assertIn(p, out)

    def test_other_roles_other_projects_and_lower_limits_are_refused_and_write_nothing(self):
        for args in ((self.section, 12, "builder", self.section), (self.section, 12, "qualifier", self.section),
                     (self.section, 12, "qualifier", self.plan), (self.section, 12, "scribe", self.plan),
                     (self.foreign, 12), ("../x", 12), (self.section, 9)):
            rc, out = self.limit(*args)
            self.assertEqual(rc, 2, (args, out))
        self.assertEqual(os.listdir(self.state), [])
        self.assertEqual(self.w.projects[self.pid]["changes"], [])


if __name__ == "__main__":
    unittest.main()
