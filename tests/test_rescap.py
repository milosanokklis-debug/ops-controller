"""The counted limits of a managed Builder's job: the PreToolUse hook (opsctl/rescap.py) counts gh commands, CI starts and
remote D1 commands; the project's manager raises a limit with `opsctl project resource-limit`."""
import io
import json
import os
import subprocess
import time
import unittest

from opsctl import managed, projectcli, state
from tests.fakes import FakeHandle
from tests.test_listener import Case
from tests.test_searchcap import SearchCapCase
from tests.memhub3 import World
try:
    from opsctl import rescap
except ImportError:
    rescap = None

RERUN = "gh run rerun 5 --failed"
D1 = "npx wrangler d1 execute hub --remote --command 'select 1'"


class CountTest(unittest.TestCase):
    """What one command text uses: (gh, ci-runs, d1-remote)."""

    def uses(self, command):
        got = rescap.uses(command)
        return tuple(got.get(k, 0) for k in ("gh", "ci-runs", "d1-remote"))

    def test_every_form_that_runs_a_counted_command(self):
        for want, commands in {
            (1, 0, 0): ["gh pr view 1", "cd /w && gh pr list", "GH_REPO=a/b gh pr view", "timeout 600 gh pr checks 1 --watch",
                        "x=$(gh pr view 1 --json state)", 'echo "state: $(gh pr view 1)"', "echo `gh pr view 1`",
                        "if gh pr view 1; then echo y; fi", "for i in 1 2; do gh pr view $i; done", "ls | xargs -n1 gh pr view",
                        "ls\ngh pr list", "bash -c 'gh pr list'", "/usr/bin/gh pr list", "(gh pr list)", "! gh pr list",
                        "opsctl job proof run --step 1 --kind ci -- gh pr checks 1", "gh run view 5 --log-failed 2>&1 | tail",
                        "gh workflow list", "gh \\\n pr list", "gh run list # don't rerun"],
            (2, 0, 0): ["gh pr view 1; gh pr view 2", "gh pr view 1 || gh pr view 2", "gh pr view $(gh pr list -q .[0].url)"],
            (1, 1, 0): [RERUN, "gh workflow run ci.yml", "gh -R me/app run rerun 5", "gh run -R me/app rerun 5",
                        "gh workflow run ci.yml --ref x"],
            (2, 2, 0): ["gh run rerun 5 && gh run rerun 6"],
            (0, 0, 1): [D1, "wrangler d1 execute hub --remote --file q.sql", "npx --yes wrangler@4 d1 export hub --remote",
                        "npx -y wrangler@4 d1 execute hub --remote",
                        "npx wrangler --config w.toml d1 execute hub --command x --remote", "cd w && npx wrangler d1 execute h --remote"],
            (1, 0, 1): [D1 + "; gh pr list"],
            (0, 0, 0): ["git status", 'opsctl job ask --text "about gh"', "opsctl job ask --text 'gh pr list; gh run rerun 5'",
                        "grep -rn gh docs", "echo gh pr list", "ls gh", "git commit -m 'use gh; gh pr list'", "cat gh.py", "",
                        "npx wrangler d1 execute hub --local --command x", "npx wrangler d1 execute hub --command x",
                        "npx wrangler deploy --dry-run", 'opsctl job ask --text "wrangler d1 execute hub --remote"',
                        "cat > n.md <<'EOF'\ndon't\ngh pr list\nEOF\ngit status", "# gh pr list\ngit status", "which gh"],
        }.items():
            for c in commands:
                with self.subTest(c):
                    self.assertEqual(self.uses(c), want)

    def test_text_that_only_names_a_counted_command_counts_nothing(self):
        for c in ("opsctl job progress --text 'saw \"`gh run rerun 1`\" refused'", 'echo "$(date) (gh run rerun 1)"',
                  'echo "done (gh run rerun 1)"', "git log -- gh", "git diff main -- gh", "grep -r -- 'gh' ."):
            with self.subTest(c):
                self.assertEqual(self.uses(c), (0, 0, 0))

    def test_help_starts_no_ci(self):
        for c in ("gh run rerun --help", "gh workflow run -h"):
            self.assertEqual(self.uses(c), (1, 0, 0), c)

    def test_a_wrappers_option_with_a_value_does_not_hide_the_command(self):
        for c in ("env -u GH_TOKEN gh pr list", "ls | xargs -I % gh pr view %", "time -p gh pr list", "env -i gh pr list",
                  "timeout -k 5 60 gh pr list"):
            self.assertEqual(self.uses(c), (1, 0, 0), c)

    def test_a_command_after_a_heredoc_or_an_open_quote_still_counts(self):
        self.assertEqual(self.uses("cat > n.md <<EOF\nit's gh\nEOF\ngh pr list"), (1, 0, 0))
        self.assertEqual(self.uses("echo don't; gh pr list"), (1, 0, 0))

    def test_a_long_command_is_counted_quickly(self):
        start = time.process_time()  # not the clock: a busy PC is not a slow scan
        for text in ("a" * 200000, "'" * 100000, "$(" * 50000, '"$(' * 30000, "\\" * 100001, "<<E\n" * 20000, "gh " * 50000):
            rescap.uses(text)
        self.assertLess(time.process_time() - start, 4)


class ResCase(SearchCapCase):
    def setUp(self):
        super().setUp()
        self.assertIsNotNone(rescap, "opsctl.rescap is missing")

    def bash(self, command, job="j1", tool="Bash", raw=None, **env):
        """(exit code, stderr) of the hook command as Claude Code runs it."""
        event = json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": command}})
        env = dict(os.environ, **{"OPSCTL_JOB_ID": job, "OPSCTL_STATE_DIR": self.state, **env})
        p = subprocess.run(["/bin/sh", "-c", rescap.COMMAND], env=env, text=True, cwd=self.state, capture_output=True,
                           input=event if raw is None else raw, timeout=60)
        return p.returncode, p.stderr

    def used(self, kind, n, job="j1"):
        self.assertTrue(rescap.take(self.state, job, {kind: n}) is None)


class HookTest(ResCase):
    def test_the_defaults(self):
        self.assertEqual(rescap.LIMITS, {"gh": 300, "ci-runs": 5, "d1-remote": 10})

    def test_the_call_after_each_limit_is_refused_with_the_way_on(self):
        for kind, n, command in (("gh", 300, "gh pr list"), ("ci-runs", 5, RERUN), ("d1-remote", 10, D1)):
            with self.subTest(kind):
                self.used(kind, n - 1, kind)
                self.assertEqual(self.bash(command, kind), (0, ""))
                rc, err = self.bash(command, kind)
                self.assertEqual(rc, 2)
                for part in ("%d of %d" % (n, n), "(%s)" % kind, "opsctl job ask", "PM"):
                    self.assertIn(part, err)
                self.assertEqual(self.bash("git status", kind)[0], 0)
                self.assertEqual(self.bash(command, "other")[0], 0)

    def test_a_refused_command_counts_nothing_of_any_kind(self):
        self.used("ci-runs", 4)
        self.assertEqual(self.bash("gh pr list; gh run rerun 1; gh run rerun 2")[0], 2)
        self.assertEqual(self.bash(RERUN)[0], 0)
        with open(os.path.join(self.state, "resources", "j1.json")) as f:
            self.assertEqual(json.load(f)["count"], {"gh": 1, "ci-runs": 5})

    def test_a_watch_started_with_monitor_counts_too(self):
        self.used("ci-runs", 5)
        self.assertEqual(self.bash(RERUN, tool="Monitor")[0], 2)

    def test_a_monitor_on_a_websocket_has_no_command_and_runs(self):
        self.assertEqual(self.bash("", raw='{"tool_name": "Monitor", "tool_input": {"ws": {"url": "wss://x"}}}'), (0, ""))

    def test_a_command_that_uses_nothing_needs_no_record(self):
        self.assertEqual(self.bash("git status")[0], 0)
        self.assertEqual(self.bash('opsctl job ask --text "about gh"')[0], 0)
        self.assertEqual(os.listdir(self.state), [])

    def test_any_counting_error_refuses(self):
        os.makedirs(os.path.join(self.state, "resources"))
        with open(os.path.join(self.state, "resources", "broken.json"), "w") as f:
            f.write("{")
        self.assertEqual(self.bash("gh pr list", "broken")[0], 2)
        self.assertEqual(self.bash("gh pr list", "../x")[0], 2)
        self.assertEqual(self.bash("gh pr list", raw="not json")[0], 2)
        self.assertEqual(self.bash("gh pr list", raw='{"tool_name": "Bash", "tool_input": {}}')[0], 2)
        self.assertEqual(self.bash("gh pr list", OPSCTL_STATE_DIR="/proc/no-such-dir")[0], 2)
        self.assertEqual(self.bash("gh pr list", PATH="/nowhere")[0], 2)
        with state.locked(os.path.join(self.state, "resources", "j1.json.lock")):
            self.assertEqual(self.bash("gh pr list")[0], 2)


class LimitTest(ResCase):
    def setUp(self):
        super().setUp()
        self.w = World()
        self.pid = self.w.create_project("work", "Big", ["o/main"], doc="d", doc_version=1)
        other = self.w.create_project("work", "Other", ["o/main"], doc="d", doc_version=1)
        job = lambda pid, role: self.w.create_job("work", "o/main", role, "p", project_id=pid, project_role=role)
        self.plan, self.section, self.foreign = job(self.pid, "plan"), job(self.pid, "section"), job(other, "section")

    def limit(self, job, kind, n, role="manager", own=None):
        out = io.StringIO()
        env = {"OPSCTL_ROLE": role, "OPSCTL_JOB_ID": own or self.plan, "OPSCTL_STATE_DIR": self.state}
        rc = projectcli.main(["resource-limit", job, kind, "--limit", str(n)], env=env, hub=self.w.device("d1", "work"), out=out)
        return rc, out.getvalue()

    def test_after_the_raise_the_command_runs_and_the_project_log_says_so(self):
        self.used("ci-runs", 5, self.section)
        self.assertEqual(self.bash(RERUN, self.section)[0], 2)
        rc, out = self.limit(self.section, "ci-runs", 6)
        self.assertEqual(rc, 0, out)
        self.assertEqual([self.bash(RERUN, self.section)[0] for _ in range(2)], [0, 2])
        said = self.w.projects[self.pid]["changes"][-1]["text"]
        for part in ("ci-runs", self.section, "6"):
            self.assertIn(part, said)

    def test_the_pm_of_a_managed_project_may_raise_it_too(self):
        self.assertEqual(self.limit(self.section, "gh", 400, role="pm")[0], 2)
        self.w.projects[self.pid]["mode"] = "managed"
        rc, out = self.limit(self.section, "gh", 400, role="pm")
        self.assertEqual(rc, 0, out)

    def test_other_roles_other_projects_and_lower_limits_are_refused_and_write_nothing(self):
        for args in ((self.section, "gh", 400, "builder", self.section), (self.section, "gh", 400, "qualifier"),
                     (self.section, "gh", 400, "scribe"), (self.foreign, "gh", 400), ("../x", "gh", 400),
                     (self.section, "gh", 299), (self.section, "ci-runs", 4), (self.section, "disk", 400)):
            rc, out = self.limit(*args)
            self.assertEqual(rc, 2, (args, out))
        self.assertEqual(os.listdir(self.state), [])
        self.assertEqual(self.w.projects[self.pid]["changes"], [])


class LaunchTest(Case):
    def hooks(self, role="builder"):
        text, hooks, _ = managed.additions(None, role, {"id": "j1", "project_id": "p"}, 0, is_managed=True)
        return json.dumps(hooks)

    def test_only_a_managed_builder_gets_the_hook(self):
        self.assertIn("rescap.py", self.hooks())
        self.assertIn("searchcap.py", self.hooks())
        for role in ("qualifier", "devops", "qa-kevin"):
            self.assertNotIn("rescap.py", self.hooks(role))

    def test_the_launches(self):
        for mode, there in (("managed", True), ("classic", False)):
            with self.subTest(mode):
                self.tearDown()
                self.setUp()
                pid = self.w.create_project("personal", "Big", ["me/app"], doc="d", doc_version=1)
                self.w.projects[pid]["mode"] = mode
                self.launcher.add(FakeHandle(ticks=10 ** 6))
                self.approved(project_id=pid, project_role="section", section_key="a")
                self.L = self.make()
                self.run_for(5)
                self.assertEqual("rescap.py" in " ".join(self.argv()), there)


del Case, SearchCapCase

if __name__ == "__main__":
    unittest.main()
