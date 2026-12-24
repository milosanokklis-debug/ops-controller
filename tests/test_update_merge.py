"""opsctl update after a merge (trigger merge, scoped to the job's repos, result posted to the job) and skipped repos
with their fix. Real temp git repos with GitHub-style origins rewritten to local bare repos; fake hub and run."""
import calendar
import json
import os
import unittest
from unittest import mock

from opsctl import listener, settings, state, updater
from opsctl.hub import HubError
from opsctl.listen.common import HOLD_MAX, MARKER_STALE, MERGE_HOLD_MAX
from tests import test_listener
from tests.fakes import FakeLauncher
from tests.memhub3 import World
from tests.test_updater import Case, FakeHub, git


class Hub(FakeHub):
    def __init__(self):
        super().__init__()
        self.notes, self.refuse = [], False

    def progress(self, jid, text, **kw):
        if self.refuse:
            raise HubError("POST /queue/%s/progress: 409 lease_lost" % jid, 409)
        self.notes.append((jid, text))
        return {}


class MergeCase(Case):
    def setUp(self):
        super().setUp()
        self.hub = Hub()
        for name, path in list(self.repos.items()):
            self.slug(path, "me/" + name)

    def slug(self, path, slug):
        bare = git(path, "remote", "get-url", "origin")
        url = "https://github.com/%s.git" % slug
        git(path, "config", "remote.origin.url", url)
        git(path, "config", "url.%s.insteadOf" % bare, url)

    def entry(self, jid="j1", repos=("me/tool",)):
        updater.merge_queue(self.sd, add={"job_id": jid, "repos": list(repos), "merged_at": "2026-11-29T10:00:00Z"})

    def marker(self, jid="j1", repos=("me/tool",)):
        os.makedirs(updater.update_dir(self.sd), exist_ok=True)
        with open(updater.marker_file(self.sd), "w") as f:
            json.dump({"job_id": jid, "repos": list(repos), "merged_at": "x"}, f)

    def pulled(self):
        return [r["name"] for r in self.result()["repos"]]


class ScopedPassTest(MergeCase):
    def test_marker_scopes_the_pass_to_the_job_repo_and_posts_to_the_job(self):
        new = self.advance("tool")
        other = self.advance("ops-qol-agents")
        self.entry()
        self.marker()
        self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())
        res = self.result()
        self.assertEqual(self.pulled(), ["tool"])
        self.assertEqual(self.head("tool"), new)
        self.assertNotEqual(self.head("ops-qol-agents"), other)
        self.assertEqual((res["trigger"], res["job_id"]), ("merge", "j1"))
        self.assertEqual(self.hub.sent[0][2]["trigger"], "merge")
        self.assertEqual(len(self.hub.notes), 1)
        jid, text = self.hub.notes[0]
        self.assertEqual(jid, "j1")
        self.assertIn(res["summary"], text)
        self.assertIn("tool: updated", text)
        self.assertEqual(updater.merge_queue(self.sd), [])
        self.assertFalse(os.path.exists(updater.marker_file(self.sd)))

    def test_a_failed_merge_pass_still_clears_its_own_queue_and_marker(self):
        p = self.repos["tool"]
        self.advance("tool")
        with open(os.path.join(p, "local"), "w") as f:
            f.write("mine\n")
        git(p, "add", "local")
        git(p, "commit", "-qm", "local only")
        self.entry()
        self.marker()
        self.assertEqual(self.go(trigger="timer"), 1, self.out.getvalue())
        self.assertEqual(self.result()["status"], "failed")
        self.assertEqual(updater.merge_queue(self.sd), [])
        self.assertFalse(os.path.exists(updater.marker_file(self.sd)))
        (jid, text), = self.hub.notes
        self.assertEqual(jid, "j1")
        self.assertIn("- tool: failed (git merge --ff-only: ", text)

    def test_merge_job_flag_scopes_a_manual_run(self):
        self.advance("tool")
        self.advance("ops-qol-agents")
        self.entry()
        self.go(merge_job="j1")
        self.assertEqual(self.pulled(), ["tool"])
        self.assertEqual(self.result()["trigger"], "merge")
        self.assertEqual(updater.merge_queue(self.sd), [])

    def test_repo_flag_alone_filters_a_manual_run(self):
        self.go(repos=["me/tool"])
        self.assertEqual(self.pulled(), ["tool"])
        self.assertEqual(self.result()["trigger"], "manual")

    def test_two_repo_job_pulls_both_in_one_pass_and_one_post(self):
        self.advance("tool")
        self.advance("personal-planner")
        self.entry(repos=["me/tool", "me/personal-planner"])
        self.marker(repos=["me/tool", "me/personal-planner"])
        self.go(trigger="timer")
        self.assertEqual(sorted(self.pulled()), ["personal-planner", "tool"])
        self.assertEqual(len(self.hub.notes), 1)
        self.assertEqual(len(self.hub.sent), 1)

    def test_a_batch_marker_runs_one_pass_and_posts_one_result_naming_every_job(self):
        self.advance("tool")
        self.advance("personal-planner")
        other = self.advance("ops-qol-agents")
        self.entry("j1")
        self.entry("j2", repos=["me/personal-planner"])
        self.entry("j3", repos=["me/tool"])
        self.entry("j4", repos=["me/ops-qol-agents"])  # queued after the listener wrote the marker: next batch
        os.makedirs(updater.update_dir(self.sd), exist_ok=True)
        with open(updater.marker_file(self.sd), "w") as f:
            json.dump({"job_id": "j1", "job_ids": ["j1", "j2", "j3", "gone"],
                       "repos": ["me/tool", "me/personal-planner"], "merged_at": "x"}, f)
        self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())
        self.assertEqual(sorted(self.pulled()), ["personal-planner", "tool"])
        self.assertNotEqual(self.head("ops-qol-agents"), other)
        self.assertEqual(len(self.hub.sent), 1)
        self.assertEqual([j for j, _ in self.hub.notes], ["j1", "j2", "j3"])
        for _, text in self.hub.notes:
            for jid in ("j1", "j2", "j3"):
                self.assertIn(jid, text.splitlines()[0])
        self.assertEqual([e["job_id"] for e in updater.merge_queue(self.sd)], ["j4"])

    def test_repo_not_cloned_here_is_skipped_and_still_posted(self):
        self.entry(repos=["me/nowhere"])
        self.marker(repos=["me/nowhere"])
        self.go(trigger="timer")
        res = self.result()
        self.assertEqual(res["status"], "skipped")
        self.assertIn("me/nowhere", res["summary"])
        self.assertIn("not cloned", res["summary"])
        self.assertEqual(self.hub.notes[0][0], "j1")
        self.assertIn(res["summary"], self.hub.notes[0][1])
        self.assertEqual(updater.merge_queue(self.sd), [])

    def test_a_refused_progress_post_is_logged_and_the_entry_still_cleared(self):
        self.hub.refuse = True
        self.entry()
        self.marker()
        self.assertEqual(self.go(trigger="timer"), 0)
        self.assertIn("not posted", self.out.getvalue())
        self.assertTrue(os.path.exists(updater.last_file(self.sd)))
        self.assertEqual(updater.merge_queue(self.sd), [])

    def test_a_job_naming_the_old_ops_pc_agents_slug_scopes_the_pass_to_ops_qol_agents(self):
        new = self.advance("ops-qol-agents")
        self.entry(repos=["me/ops-pc-agents"])
        self.marker(repos=["me/ops-pc-agents"])
        self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())
        self.assertEqual(self.pulled(), ["ops-qol-agents"])
        self.assertEqual(self.head("ops-qol-agents"), new)

    def test_timer_pass_without_a_marker_is_a_full_pass_and_posts_to_queued_jobs(self):
        self.entry("j1")
        self.entry("j2", repos=["me/ops-qol-agents"])
        self.go(trigger="timer")
        res = self.result()
        self.assertEqual(res["trigger"], "timer")
        self.assertNotIn("job_id", res)
        self.assertIn("tool", self.pulled())
        self.assertIn("ops-qol-agents", self.pulled())
        self.assertEqual(sorted(j for j, _ in self.hub.notes), ["j1", "j2"])
        self.assertEqual(updater.merge_queue(self.sd), [])

    def test_a_stale_marker_does_not_scope_the_pass(self):
        self.marker("gone")
        self.go(trigger="timer")
        self.assertEqual(self.result()["trigger"], "timer")
        self.assertFalse(os.path.exists(updater.marker_file(self.sd)))

    def test_a_pending_command_wins_over_the_marker(self):
        os.makedirs(updater.update_dir(self.sd), exist_ok=True)
        with open(updater.pending_file(self.sd), "w") as f:
            json.dump({"command_id": "c7"}, f)
        self.entry()
        self.marker()
        self.go(trigger="timer")
        self.assertEqual(self.hub.sent[0][:2], ("command", "c7"))
        self.assertEqual([j for j, _ in self.hub.notes], ["j1"])  # a full pass answers the queued job too
        self.assertEqual(updater.merge_queue(self.sd), [])

    def test_busy_gate_keeps_the_entry(self):
        state.update(self.sd, listener={"slots": {"j9": {"role": "builder", "state": "running", "pid": None}}})
        self.entry()
        self.marker()
        self.go(trigger="timer")
        self.assertEqual(self.result()["status"], "deferred")
        self.assertEqual([e["job_id"] for e in updater.merge_queue(self.sd)], ["j1"])
        self.assertEqual(self.hub.notes, [])

    def test_slots_of_review_jobs_do_not_hold_the_gate_but_a_running_one_does(self):
        self.hub.jobs_list = [{"id": "j5", "state": "review"}, {"id": "j1", "state": "done"}]
        state.update(self.sd, listener={"slots": {"j5": {"role": "builder", "state": "dead"},
                                                  "j1": {"role": "builder", "state": "dead"}}})
        self.entry()
        self.marker()
        self.go(trigger="timer")
        self.assertEqual(self.pulled(), ["tool"])
        state.update(self.sd, listener={"slots": {"j5": {"role": "builder", "state": "running"}}})
        self.entry("j2")
        self.marker("j2")
        self.go(trigger="timer")
        self.assertEqual(self.result()["status"], "deferred")

    def test_post_phase_carries_the_job_and_the_filter(self):
        self.slug(self.repos["ops-controller"], "milosanokklis-debug/ops-controller")
        self.advance("ops-controller")
        self.advance("tool")
        opsctl = os.path.join(self.repos["ops-controller"], "bin", "opsctl")
        seen = {}

        def child(argv):
            if argv[:4] == [opsctl, "update", "--phase", "post"]:
                with open(argv[-1]) as h:
                    seen["st"] = json.load(h)
                updater.run(self.make(), phase="post", state_file=argv[-1])
        self.run.hook = child
        self.entry(repos=["milosanokklis-debug/ops-controller"])
        self.marker(repos=["milosanokklis-debug/ops-controller"])
        self.go(trigger="timer")
        self.assertEqual((seen["st"]["job_id"], seen["st"]["repo_filter"]), ("j1", ["milosanokklis-debug/ops-controller"]))
        self.assertEqual(self.pulled(), ["ops-controller"])
        self.assertEqual(self.result()["job_id"], "j1")
        self.assertEqual([j for j, _ in self.hub.notes], ["j1"])


class RenamedAgentsRepoTest(MergeCase):
    """The agents checkout's origin and the merge entry may each still use the old name ops-pc-agents."""
    OLD, NEW = "me/ops-pc-agents", "me/ops-qol-agents"

    def merge_of(self, *names, jid="j1"):
        ids = [jid + str(i) for i in range(len(names))]
        for i, name in zip(ids, names):
            self.entry(i, repos=[name])
        os.makedirs(updater.update_dir(self.sd), exist_ok=True)
        with open(updater.marker_file(self.sd), "w") as f:
            json.dump({"job_id": ids[0], "job_ids": ids, "repos": list(names), "merged_at": "x"}, f)
        new = self.advance("ops-qol-agents", paths=["install.sh"])
        self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())
        return new

    def assert_deployed(self, new):
        self.assertEqual(self.head("ops-qol-agents"), new)
        self.assertEqual(self.pulled(), ["ops-qol-agents"])
        self.assertIn((["./install.sh", "--lane", "personal"], self.repos["ops-qol-agents"]), self.run.log)
        self.assertIn(["systemctl", "--user", "try-restart", "ops-pc-concierge.service"], self.run.cmds())
        self.assertIn("1 updated", self.result()["summary"])
        self.assertNotIn("not cloned", self.out.getvalue() + json.dumps(self.result()))

    def test_cabe2c2e_old_origin_old_entry_is_deployed(self):
        self.slug(self.repos["ops-qol-agents"], self.OLD)
        self.assert_deployed(self.merge_of(self.OLD))

    def test_cabe2c2e_old_origin_new_entry_is_deployed(self):
        self.slug(self.repos["ops-qol-agents"], self.OLD)
        self.assert_deployed(self.merge_of(self.NEW))

    def test_cabe2c2e_old_origin_main_poll_entry_is_deployed_and_dropped(self):
        self.slug(self.repos["ops-qol-agents"], self.OLD)
        self.assert_deployed(self.merge_of(self.OLD, jid="main:%s@abc123" % self.OLD))
        self.assertEqual(updater.merge_queue(self.sd), [])

    def test_cabe2c2e_entries_for_both_names_pull_the_checkout_once(self):
        self.slug(self.repos["ops-qol-agents"], self.OLD)
        self.assert_deployed(self.merge_of(self.OLD, self.NEW))

    def hub_pass(self, origin, entry):
        hub_sd = os.path.join(self.home, ".local", "state", "opsctl-hub")
        updater.merge_queue(hub_sd, add={"job_id": "h1", "repos": [entry], "merged_at": "x"})
        path = os.path.join(self.home, "code-hub", "ops-pc-agents")
        git(self.origins, "clone", "-q", os.path.join(self.origins, "ops-qol-agents.git"), path)
        self.slug(path, origin)
        new = self.advance("ops-qol-agents")
        self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())
        self.assertEqual(git(path, "rev-parse", "HEAD"), new)
        last = updater._read_json(updater.last_file(hub_sd))
        self.assertNotIn("not cloned", self.out.getvalue() + json.dumps(last))

    def test_cabe2c2e_hub_old_entry_new_origin_is_not_missing(self):
        self.hub_pass(origin=self.NEW, entry=self.OLD)

    def test_cabe2c2e_hub_new_entry_old_origin_is_not_missing(self):
        self.hub_pass(origin=self.OLD, entry=self.NEW)


class MainPollPassTest(MergeCase):
    """A main poll entry (main:<repo>@<sha7>, no job held): its pass posts no job progress and drops the entry, ok or
    not; dirty and off-branch checkouts stay skipped."""
    JID = "main:me/tool@abc1234"

    def test_a_poll_entry_pass_posts_no_progress_and_drops_the_entry(self):
        new = self.advance("tool")
        self.entry(self.JID)
        self.marker(self.JID)
        self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())
        res = self.result()
        self.assertEqual((res["trigger"], self.pulled(), self.head("tool")), ("merge", ["tool"], new))
        self.assertNotIn("job_id", res)
        self.assertNotIn("job_id", self.hub.sent[0][2])
        self.assertEqual(self.hub.notes, [])
        self.assertEqual(updater.merge_queue(self.sd), [])

    def test_a_poll_entry_beside_a_held_job_posts_only_to_the_job(self):
        self.advance("tool")
        self.entry(self.JID)
        self.entry("j1")
        os.makedirs(updater.update_dir(self.sd), exist_ok=True)
        with open(updater.marker_file(self.sd), "w") as f:
            json.dump({"job_id": self.JID, "job_ids": [self.JID, "j1"], "repos": ["me/tool"], "merged_at": "x"}, f)
        self.go(trigger="timer")
        self.assertEqual([j for j, _ in self.hub.notes], ["j1"])
        self.assertEqual(self.result()["job_id"], "j1")
        self.assertEqual(updater.merge_queue(self.sd), [])

    def test_a_dirty_checkout_still_ends_skipped_dirty_and_the_entry_goes(self):
        before = self.head("tool")
        self.advance("tool")
        with open(os.path.join(self.repos["tool"], "README"), "a") as f:
            f.write("mine\n")
        self.entry(self.JID)
        self.marker(self.JID)
        self.go(trigger="timer")
        self.assertEqual(self.by_name(self.result())["tool"]["result"], "skipped_dirty")
        self.assertEqual(self.head("tool"), before)
        self.assertEqual(self.hub.notes, [])
        self.assertEqual(updater.merge_queue(self.sd), [])

    def test_poll_git_reads_the_remote_and_fetches_nothing(self):
        from opsctl import config
        from opsctl.listen import updates

        class Accounts:
            def __init__(self):
                self.asked = []

            def env_for(self, slug):
                self.asked.append(slug)
                return {}
        p = self.repos["ops-qol-agents"]
        tracked = git(p, "rev-parse", "refs/remotes/origin/main")
        new = self.advance("ops-qol-agents")
        acc = Accounts()
        env = {"PATH": os.environ["PATH"], "HOME": self.home}
        L = listener.Listener(
            hub=World(now=test_listener.T0).device("d1", "personal"), launcher=FakeLauncher(), state_dir=self.sd,
            lane="personal", env=env, prepare=lambda job, role: (None, {}), usage=test_listener.StubUsage(),
            log=lambda m: None, disk_free=lambda: 50.0, systemctl=test_listener.FakeSystemctl(), device="me@pc",
            session_exists=lambda cwd, sid: True, poll_git=updates.poll_git(acc.env_for, env))
        with mock.patch.object(config, "HERE", self.repos["ops-controller"]):
            L._main_poll(test_listener.T0)
        self.assertEqual([e["job_id"] for e in updater.merge_queue(self.sd)], ["main:me/ops-qol-agents@" + new[:7]])
        self.assertEqual(git(p, "rev-parse", "refs/remotes/origin/main"), tracked)
        self.assertNotEqual(self.head("ops-qol-agents"), new)
        self.assertIn("me/ops-qol-agents", acc.asked)


class QuietMergeTest(MergeCase):
    def merge_pass(self):
        self.entry("j1")
        self.entry("j2", repos=["me/ops-qol-agents"])
        os.makedirs(updater.update_dir(self.sd), exist_ok=True)
        with open(updater.marker_file(self.sd), "w") as f:
            json.dump({"job_id": "j1", "job_ids": ["j1", "j2"], "repos": [], "merged_at": "x"}, f)
        return self.go(trigger="timer")

    def test_an_all_current_merge_pass_posts_no_notice(self):
        self.assertEqual(self.merge_pass(), 0, self.out.getvalue())
        res = self.result()
        self.assertEqual((res["trigger"], res["status"]), ("merge", "ok"))
        self.assertEqual((self.hub.flags, self.hub.notice_jobs, self.hub.board), ([], [], []))
        self.assertEqual(len(self.hub.sent), 1)
        self.assertEqual([j for j, _ in self.hub.notes], ["j1", "j2"])
        self.assertEqual(self.line(), "Kit update completed on me@pc")
        self.assertEqual(updater.merge_queue(self.sd), [])

    def test_a_merge_pass_that_needs_attention_or_updated_posts_no_notice(self):
        merge = updater.Updater.merge
        for result in ("skipped_dirty", "skipped_branch", "failed", "rolled_back", "updated"):
            with self.subTest(result=result):
                self.hub.notice_jobs = []

                def forced(u, r, result=result):
                    merge(u, r)
                    if r["name"] == "tool":
                        r["result"] = result
                with mock.patch.object(updater.Updater, "merge", forced):
                    self.merge_pass()
                self.assertEqual(self.hub.notice_jobs, [])
                self.assertEqual([f for f in self.hub.flags if f[2].startswith("Kit update")], [])
                want = "Kit update completed" if result == "updated" else "Kit update failed"
                self.assertTrue(self.line().startswith(want), self.line())

    def test_a_failed_check_in_an_all_current_merge_pass_fails(self):
        self.run.active["ops-pc-concierge.service"] = False
        self.merge_pass()
        self.assertEqual(self.result()["status"], "failed")
        self.assertTrue(self.line().startswith("Kit update failed"), self.line())

    def test_a_crash_in_a_merge_pass_fails(self):
        with mock.patch.object(updater.Updater, "post", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.merge_pass()
        self.assertTrue(self.line().startswith("Kit update failed on me@pc: crashed in post"), self.line())

    def test_an_all_current_timer_or_manual_pass_posts_no_notice(self):
        for trigger in ("timer", "manual"):
            with self.subTest(trigger=trigger):
                self.go(trigger=trigger)
                self.assertEqual((self.hub.flags, self.hub.notice_jobs), ([], []))
                self.assertEqual(self.line(), "Kit update completed on me@pc")


class SkipFixTest(MergeCase):
    def test_dirty_and_off_branch_repos_carry_a_fix_on_the_board_and_in_the_summary(self):
        with open(os.path.join(self.repos["tool"], "README"), "a") as f:
            f.write("local edit\n")
        git(self.repos["ops-qol-agents"], "checkout", "-qb", "feature")
        self.go()
        res = self.result()
        r = self.by_name(res)
        p = self.repos["tool"]
        self.assertEqual(r["tool"]["fix"],
                         "commit or stash the changes in %s (git -C %s status), then run opsctl update" % (p, p))
        self.assertEqual(r["ops-qol-agents"]["fix"], "git -C %s switch main" % self.repos["ops-qol-agents"])
        self.assertIn("skipped: ops-qol-agents (skipped_branch), tool (skipped_dirty)", res["summary"])
        self.assertEqual(self.hub.board, [])  # the owner's work: no Devops
        self.assertIn("fix: git -C %s switch main" % self.repos["ops-qol-agents"], self.line())
        self.assertIn("(+1 more)", self.line())

    def test_skipped_repos_stay_in_a_devops_prompt_as_the_owners_work(self):
        with open(os.path.join(self.repos["tool"], "README"), "a") as f:
            f.write("local edit\n")
        self.advance("ops-qol-agents")
        self.run.rc[("./install.sh",)] = 1
        self.go()
        self.assertEqual(len(self.hub.board), 1)
        prompt = self.hub.board[0]["prompt"]
        self.assertIn("skipped_dirty", prompt)
        self.assertIn("fix: commit or stash", prompt)
        self.assertIn("never discard, stash or switch", prompt)

    def test_no_default_branch_says_how_to_set_origin_head(self):
        p = self.repos["tool"]
        git(p, "remote", "set-head", "origin", "-d")
        git(p, "branch", "-qm", "main", "trunk")
        git(p, "update-ref", "-d", "refs/remotes/origin/main")
        self.go()
        fix = self.by_name(self.result())["tool"]["fix"]
        self.assertIn("git -C %s remote set-head origin --auto" % p, fix)

    def test_a_clean_repo_has_no_fix(self):
        self.go()
        self.assertNotIn("fix", self.by_name(self.result())["tool"])


class SiblingDrainTest(MergeCase):
    """A pass of the default instance runs the hub instance's queued merges on the hub's own work root (here none of
    its repos is cloned there) and clears its queue entries and marker: the shared opsctl-update.service always runs
    as the default instance."""
    def setUp(self):
        super().setUp()
        self.hub_sd = os.path.join(self.home, ".local", "state", "opsctl-hub")
        updater.merge_queue(self.hub_sd, add={"job_id": "h1", "repos": ["me/tool"], "merged_at": "x"})
        with open(updater.marker_file(self.hub_sd), "w") as f:
            json.dump({"job_id": "h1", "job_ids": ["h1"], "repos": ["me/tool"], "merged_at": "x"}, f)

    def make(self, **kw):
        kw.setdefault("env", {"PATH": os.environ["PATH"], "HOME": self.home, "OPSCTL_STATE_DIR": self.sd})
        return super().make(**kw)

    def test_an_ok_pass_clears_the_hub_queue_and_marker(self):
        self.advance("tool")
        self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())
        self.assertEqual(updater.merge_queue(self.hub_sd), [])
        self.assertFalse(os.path.exists(updater.marker_file(self.hub_sd)))
        self.assertIn("cleared 1 entries of %s" % self.hub_sd, self.out.getvalue())

    def test_a_pass_scoped_to_other_repos_still_runs_the_hub_merges(self):
        self.entry("j1", repos=["me/ops-qol-agents"])
        self.marker("j1", repos=["me/ops-qol-agents"])
        self.go(trigger="timer")
        self.assertEqual(self.pulled(), ["ops-qol-agents"])
        self.assertEqual(updater.merge_queue(self.hub_sd), [])
        self.assertFalse(os.path.exists(updater.marker_file(self.hub_sd)))
        last = updater._read_json(updater.last_file(self.hub_sd))
        self.assertEqual((last["status"], last["job_id"]), ("skipped", "h1"))
        self.assertIn("me/tool not cloned", last["summary"])

    def test_an_entry_without_repos_clears_on_any_pass(self):
        updater.merge_queue(self.hub_sd, add={"job_id": "h2", "repos": [], "merged_at": "x"})
        self.entry("j1")
        self.marker("j1")
        self.go(trigger="timer")
        self.assertEqual(updater.merge_queue(self.hub_sd), [])
        self.assertFalse(os.path.exists(updater.marker_file(self.hub_sd)))

    def test_the_marker_stays_while_one_of_its_jobs_queued_during_the_pass_is_queued(self):
        with open(updater.marker_file(self.hub_sd), "w") as f:
            json.dump({"job_id": "h1", "job_ids": ["h1", "h2"], "repos": [], "merged_at": "x"}, f)
        merge = updater.Updater.merge

        def merged_meanwhile(u, r):
            merge(u, r)
            if r["name"] == "tool":
                updater.merge_queue(self.hub_sd, add={"job_id": "h2", "repos": ["me/tool"], "merged_at": "x"})
        with mock.patch.object(updater.Updater, "merge", merged_meanwhile):
            self.go(trigger="timer")
        self.assertEqual([e["job_id"] for e in updater.merge_queue(self.hub_sd)], ["h2"])
        self.assertTrue(os.path.exists(updater.marker_file(self.hub_sd)))

    def test_a_job_queued_during_the_pass_stays(self):
        merge = updater.Updater.merge

        def merged_meanwhile(u, r):
            merge(u, r)
            if r["name"] == "tool":
                updater.merge_queue(self.hub_sd, add={"job_id": "h2", "repos": ["me/tool"], "merged_at": "x"})
        with mock.patch.object(updater.Updater, "merge", merged_meanwhile):
            self.go(trigger="timer")
        self.assertEqual([e["job_id"] for e in updater.merge_queue(self.hub_sd)], ["h2"])

    def test_a_marker_already_gone_does_not_break_the_pass(self):
        remove = os.remove

        def gone_first(p):
            if p == updater.marker_file(self.hub_sd):
                remove(p)  # the hub listener's hold gave up in between
            remove(p)
        with mock.patch.object(updater.os, "remove", gone_first):
            self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())
        self.assertEqual(updater.merge_queue(self.hub_sd), [])
        self.assertEqual(self.line(), "Kit update completed on me@pc")

    def test_an_unreadable_sibling_queue_does_not_stop_the_pass(self):
        real = updater.merge_queue

        def broken(sd, **kw):
            if sd == self.hub_sd:
                raise PermissionError(13, "Permission denied", updater.merge_file(sd))
            return real(sd, **kw)
        with mock.patch.object(updater, "merge_queue", broken):
            self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())
        self.assertEqual(self.result()["status"], "ok")
        self.assertIn("could not read the merge queue of %s" % self.hub_sd, self.out.getvalue())

    def test_a_missing_sibling_dir_is_not_created(self):
        self.go(trigger="timer")
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local", "state", "opsctl")))


class HoldGiveUpTest(test_listener.Case):
    """A marker or queue entry nothing clears holds Builder claims for HOLD_MAX at most, then the hold lifts with one
    log line; a running update unit is a real pass and keeps holding."""
    def setUp(self):
        super().setUp()
        self.sc = test_listener.FakeSystemctl()
        self.logs = []
        self.L = self.make(systemctl=self.sc, device="me@pc", log=self.logs.append)

    def merged(self, jid):
        updater.merge_queue(self.sd, add={"job_id": jid, "repos": ["me/app"], "merged_at": "x"})
        with open(updater.marker_file(self.sd), "w") as f:
            json.dump({"job_id": jid, "job_ids": [jid], "repos": ["me/app"], "merged_at": "x"}, f)

    def gave_up(self):
        return [m for m in self.logs if "gave up" in m]

    def test_a_stuck_queue_and_marker_stop_holding_after_hold_max(self):
        t0 = test_listener.T0
        self.merged("j1")
        self.assertTrue(self.L._hold_builders(t0))
        self.L.merge_tried["j1"] = t0
        self.assertTrue(self.L._hold_builders(t0 + MERGE_HOLD_MAX + 1))
        self.assertTrue(self.L._hold_builders(t0 + HOLD_MAX - 1))
        self.assertFalse(self.L._hold_builders(t0 + HOLD_MAX + 1))
        self.assertEqual(len(self.gave_up()), 1, self.logs)
        self.assertIn("update hold gave up after %ds" % (HOLD_MAX + 1), self.gave_up()[0])
        self.assertIn("j1", self.gave_up()[0])
        self.assertFalse(os.path.exists(updater.marker_file(self.sd)))
        self.merged("j1")  # the hourly retry writes the marker again for the same job
        self.assertFalse(self.L._hold_builders(t0 + HOLD_MAX + 7200))
        self.assertEqual(len(self.gave_up()), 1, self.logs)
        self.merged("j2")
        self.assertTrue(self.L._hold_builders(t0 + HOLD_MAX + 7300))

    def test_a_queue_only_hold_gives_up_after_merge_hold_max(self):
        t0 = test_listener.T0
        updater.merge_queue(self.sd, add={"job_id": "j1", "repos": ["me/app"], "merged_at": "x"})
        self.assertTrue(self.L._hold_builders(t0))
        self.assertTrue(self.L._hold_builders(t0 + MERGE_HOLD_MAX - 1))
        self.assertFalse(self.L._hold_builders(t0 + MERGE_HOLD_MAX + 1))
        self.assertEqual(len(self.gave_up()), 1, self.logs)
        self.assertIn("update hold gave up after %ds" % (MERGE_HOLD_MAX + 1), self.gave_up()[0])

    def test_a_queue_hold_after_a_running_unit_counts_from_when_only_the_queue_holds(self):
        t0 = test_listener.T0
        self.sc.active = True
        self.assertTrue(self.L._hold_builders(t0))
        self.sc.active = False
        t1 = t0 + 2 * MERGE_HOLD_MAX
        updater.merge_queue(self.sd, add={"job_id": "j2", "repos": ["me/app"], "merged_at": "x"})
        self.assertTrue(self.L._hold_builders(t1))
        self.assertTrue(self.L._hold_builders(t1 + MERGE_HOLD_MAX - 1))
        self.assertFalse(self.L._hold_builders(t1 + MERGE_HOLD_MAX + 1))
        self.assertEqual(len(self.gave_up()), 1, self.logs)

    def test_a_job_queued_right_after_a_queue_give_up_holds_the_full_time(self):
        t0 = test_listener.T0
        updater.merge_queue(self.sd, add={"job_id": "j1", "repos": ["me/app"], "merged_at": "x"})
        self.L._hold_builders(t0)
        self.assertFalse(self.L._hold_builders(t0 + MERGE_HOLD_MAX + 1))
        t1 = t0 + MERGE_HOLD_MAX + 2
        updater.merge_queue(self.sd, add={"job_id": "j2", "repos": ["me/app"], "merged_at": "x"})
        self.assertTrue(self.L._hold_builders(t1))
        self.assertTrue(self.L._hold_builders(t1 + MERGE_HOLD_MAX - 1))
        self.assertFalse(self.L._hold_builders(t1 + MERGE_HOLD_MAX + 1))

    def test_a_running_unit_keeps_holding(self):
        t0 = test_listener.T0
        self.merged("j1")
        self.sc.active = True
        self.assertTrue(self.L._hold_builders(t0))
        self.assertTrue(self.L._hold_builders(t0 + HOLD_MAX + 1))
        self.assertEqual(self.gave_up(), [])
        self.assertTrue(os.path.exists(updater.marker_file(self.sd)))

    def test_a_stale_marker_with_an_inactive_unit_lapses_and_the_queue_is_retried(self):
        t0 = test_listener.T0
        self.merged("j1")
        os.utime(updater.marker_file(self.sd), (t0, t0))
        self.assertTrue(self.L._hold_builders(t0 + MARKER_STALE - 1))
        self.assertTrue(os.path.exists(updater.marker_file(self.sd)))
        self.assertIn("queued merge(s) j1", self.L._update_pending(t0 + MARKER_STALE + 1))
        self.assertFalse(os.path.exists(updater.marker_file(self.sd)))
        self.assertEqual(len([m for m in self.logs if "lapsed" in m]), 1, self.logs)
        self.L.merge_tried["j1"] = t0 + MARKER_STALE + 1
        self.assertFalse(self.L._hold_builders(t0 + MARKER_STALE + 2))

    def test_a_stale_marker_with_a_running_unit_still_holds(self):
        t0 = test_listener.T0
        self.merged("j1")
        os.utime(updater.marker_file(self.sd), (t0, t0))
        self.sc.active = True
        self.assertTrue(self.L._hold_builders(t0 + MARKER_STALE + 1))
        self.assertTrue(os.path.exists(updater.marker_file(self.sd)))

    def test_the_hold_logs_why_it_starts_and_lifts(self):
        t0 = test_listener.T0
        self.merged("j1")
        self.L._hold_builders(t0)
        updater.merge_queue(self.sd, remove=["j1"])
        os.remove(updater.marker_file(self.sd))
        self.assertFalse(self.L._hold_builders(t0 + 60))
        self.assertIn("merge-run.json", self.logs[0])
        self.assertIn("held 60s", self.logs[1])


class TwoInstanceTest(MergeCase):
    """The hub instance's listener queues a merge and starts the shared opsctl-update.service; that unit's pass runs
    as the default instance and still releases the hub listener's Builder claims."""
    def test_a_hub_listener_merge_is_drained_by_the_default_instance_pass(self):
        t0 = test_listener.T0
        hub_sd = os.path.join(self.home, ".local", "state", "opsctl-hub")
        sc, logs = test_listener.FakeSystemctl(), []
        L = listener.Listener(
            hub=World(now=t0).device("d1", "personal"), launcher=FakeLauncher(), state_dir=hub_sd, lane="personal",
            env={"PATH": "/bin", "HOME": self.home, "OPSCTL_INSTANCE": "hub"}, prepare=lambda job, role: (None, {}),
            usage=test_listener.StubUsage(), log=logs.append, disk_free=lambda: 50.0, systemctl=sc, device="me@pc",
            session_exists=lambda cwd, sid: True)
        updater.merge_queue(hub_sd, add={"job_id": "h1", "repos": ["me/tool"], "merged_at": "x", "queued_at": t0})
        L._merge_update(t0 + listener.MERGE_SETTLE)
        self.assertEqual(sc.starts(), [["systemctl", "--user", "start", "--no-block", "opsctl-update.service"]])
        self.assertTrue(os.path.exists(updater.marker_file(hub_sd)))
        self.assertTrue(L._hold_builders(t0 + listener.MERGE_SETTLE))
        self.advance("tool")
        self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())  # the unit: the default instance's env
        sc.active = False
        self.assertFalse(L._hold_builders(t0 + listener.MERGE_SETTLE + 60))
        self.assertEqual(updater.merge_queue(hub_sd), [])
        self.assertFalse(os.path.exists(updater.marker_file(hub_sd)))
        self.assertEqual([m for m in logs if "gave up" in m and "hold" in m], [])
        self.assertIn("claims resumed", logs[-1])

    def hub_pass(self, diverge=False):
        """A hub-instance merge of me/tool queued with its marker, ~/code-hub/tool behind origin (or diverged from
        it), then the shared unit's pass: the default instance's env."""
        self.hub_sd = os.path.join(self.home, ".local", "state", "opsctl-hub")
        updater.merge_queue(self.hub_sd, add={"job_id": "h1", "repos": ["me/tool"], "merged_at": "x"})
        with open(updater.marker_file(self.hub_sd), "w") as f:
            json.dump({"job_id": "h1", "job_ids": ["h1"], "repos": ["me/tool"], "merged_at": "x"}, f)
        self.hub_tool = os.path.join(self.home, "code-hub", "tool")
        git(self.origins, "clone", "-q", os.path.join(self.origins, "tool.git"), self.hub_tool)
        self.slug(self.hub_tool, "me/tool")
        if diverge:
            with open(os.path.join(self.hub_tool, "local"), "w") as f:
                f.write("mine\n")
            git(self.hub_tool, "add", "local")
            git(self.hub_tool, "commit", "-qm", "local only")
        self.hub_before = git(self.hub_tool, "rev-parse", "HEAD")
        new = self.advance("tool")
        rc = self.go(trigger="timer")
        return rc, new, updater._read_json(updater.last_file(self.hub_sd))

    def test_the_hub_instances_own_checkout_is_pulled_and_its_result_written(self):
        rc, new, last = self.hub_pass()
        self.assertEqual(rc, 0, self.out.getvalue())
        self.assertEqual(git(self.hub_tool, "rev-parse", "HEAD"), new)
        self.assertEqual(self.head("tool"), new)
        self.assertEqual((last["trigger"], last["status"], last["job_id"]), ("merge", "ok", "h1"))
        self.assertEqual([(r["path"], r["result"]) for r in last["repos"]], [(self.hub_tool, "updated")])
        self.assertEqual(updater.merge_queue(self.hub_sd), [])
        self.assertFalse(os.path.exists(updater.marker_file(self.hub_sd)))
        notes = [t for j, t in self.hub.notes if j == "h1"]
        self.assertEqual(len(notes), 1)
        self.assertIn("- tool: updated", notes[0])
        self.assertIn("cleared 1 entries of %s" % self.hub_sd, self.out.getvalue())
        self.assertIn("hub instance: ok: 1 updated", self.result()["summary"])

    def test_the_hub_instances_notes_go_through_its_own_hub_client(self):
        own, made = Hub(), []

        def make_hub(env, sd):
            made.append((env.get("OPSCTL_INSTANCE"), sd))
            return own
        self.hub_sd = os.path.join(self.home, ".local", "state", "opsctl-hub")
        updater.merge_queue(self.hub_sd, add={"job_id": "h1", "repos": ["me/tool"], "merged_at": "x"})
        self.assertEqual(self.go(trigger="timer", make_hub=make_hub), 0, self.out.getvalue())
        self.assertEqual(made, [("hub", self.hub_sd)])
        self.assertEqual([j for j, _ in own.notes], ["h1"])
        self.assertNotIn("h1", [j for j, _ in self.hub.notes])

    def test_a_failed_hub_pull_is_reported_and_releases_the_hub_listeners_hold(self):
        t0 = test_listener.T0
        logs = []
        L = listener.Listener(
            hub=World(now=t0).device("d1", "personal"), launcher=FakeLauncher(),
            state_dir=os.path.join(self.home, ".local", "state", "opsctl-hub"), lane="personal",
            env={"PATH": "/bin", "HOME": self.home, "OPSCTL_INSTANCE": "hub"}, prepare=lambda job, role: (None, {}),
            usage=test_listener.StubUsage(), log=logs.append, disk_free=lambda: 50.0,
            systemctl=test_listener.FakeSystemctl(), device="me@pc", session_exists=lambda cwd, sid: True)
        rc, _, last = self.hub_pass(diverge=True)
        self.assertEqual(rc, 1, self.out.getvalue())
        self.assertEqual(last["status"], "failed")
        self.assertEqual([r["result"] for r in last["repos"]], ["failed"])
        self.assertEqual(git(self.hub_tool, "rev-parse", "HEAD"), self.hub_before)
        self.assertEqual(git(self.hub_tool, "stash", "list"), "")
        note = [t for j, t in self.hub.notes if j == "h1"][0]
        self.assertIn("failed", note.splitlines()[0])
        self.assertIn("- tool: failed (git merge --ff-only: ", note)
        self.assertEqual(updater.merge_queue(self.hub_sd), [])
        self.assertFalse(os.path.exists(updater.marker_file(self.hub_sd)))
        self.assertFalse(L._hold_builders(t0 + 60))
        self.assertEqual([m for m in logs if "gave up" in m], [])
        self.assertEqual(self.result()["status"], "failed")

    def test_a_busy_hub_lock_skips_the_hub_merges_and_keeps_them(self):
        hub_sd = os.path.join(self.home, ".local", "state", "opsctl-hub")
        updater.merge_queue(hub_sd, add={"job_id": "h1", "repos": ["me/tool"], "merged_at": "x"})
        h = updater.lock(hub_sd)
        try:
            self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())
        finally:
            h.close()
        self.assertEqual([e["job_id"] for e in updater.merge_queue(hub_sd)], ["h1"])
        self.assertIn("another update pass is running", self.out.getvalue())
        self.assertEqual(updater._read_json(updater.last_file(hub_sd)), {})

    def test_unreadable_hub_settings_fail_its_merges_and_still_clear_them(self):
        hub_sd = os.path.join(self.home, ".local", "state", "opsctl-hub")
        updater.merge_queue(hub_sd, add={"job_id": "h1", "repos": ["me/tool"], "merged_at": "x"})
        cfg = os.path.join(self.home, ".config", "opsctl-hub", "opsctl")
        os.makedirs(cfg)
        with open(os.path.join(cfg, "settings.json"), "w") as f:
            f.write('{"github": "nope"}')
        self.assertEqual(self.go(trigger="timer"), 1, self.out.getvalue())
        last = updater._read_json(updater.last_file(hub_sd))
        self.assertEqual(last["status"], "failed")
        self.assertIn("github must be", last["steps"][0]["detail"])
        self.assertEqual(updater.merge_queue(hub_sd), [])
        self.assertIn("h1", [j for j, _ in self.hub.notes])


class InstanceConvergeTest(MergeCase):
    """c1fe0551 step 3: every pass sets up, restarts and checks each instance whose controller moved."""
    def setUp(self):
        super().setUp()
        self.hub_sd = os.path.join(self.home, ".local", "state", "opsctl-hub")
        os.makedirs(self.hub_sd)
        cfg = os.path.join(self.home, ".config", "opsctl-hub", "opsctl")
        os.makedirs(cfg)
        with open(os.path.join(cfg, "settings.json"), "w") as f:
            json.dump({"lane": "hub"}, f)
        self.hubctl = self.make_repo("hubctl", os.path.join(self.home, "code-hub", "ops-controller"))
        d = os.path.join(self.home, ".config", "systemd", "user")
        os.makedirs(os.path.join(d, "default.target.wants"))
        with open(os.path.join(d, "opsctl-listen@.service"), "w") as f:
            f.write("[Service]\nEnvironment=OPSCTL_INSTANCE=%%i\nExecStart=%s/bin/opsctl listen\n" % self.hubctl)
        os.symlink("../opsctl-listen@.service", os.path.join(d, "default.target.wants", "opsctl-listen@hub.service"))
        with open(os.path.join(d, "opsctl-listen.service"), "w") as f:
            f.write("[Service]\nExecStart=%s/bin/opsctl listen\n" % self.repos["ops-controller"])
        self.run.active["opsctl-listen@hub.service"] = True
        self.opsctl = os.path.join(self.hubctl, "bin", "opsctl")

    def hub_setups(self):
        return [(a, e.get("OPSCTL_INSTANCE")) for a, e in self.run.envs if a[:2] == [self.opsctl, "setup"]]

    def test_c1fe0551_sibling_instance_setup_restart(self):
        new = self.advance("hubctl")
        self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())
        self.assertEqual(git(self.hubctl, "rev-parse", "HEAD"), new)
        self.assertEqual(self.hub_setups(), [([self.opsctl, "setup", "--lane", "hub", "--no-pull"], "hub")])
        self.assertIn(["systemctl", "--user", "is-active", "opsctl-listen@hub.service"], self.run.cmds())
        res = self.result()
        steps = [s for s in res["steps"] if s.get("instance") == "hub"]
        self.assertEqual([(s["name"], s["result"]) for s in steps],
                         [("install ops-controller (hub)", "ok"), ("check listener (hub)", "ok")])
        self.assertEqual(res["versions"]["hub"]["ops-controller"], new)
        self.assertEqual(res["versions"]["default"]["ops-controller"], self.head("ops-controller"))
        self.assertEqual(res["instance"], "default")

    def test_c1fe0551_instance_setup_waits_for_a_spawn_that_began_after_the_gate(self):
        def hook(argv):
            if argv[:3] == ["systemctl", "--user", "is-active"]:
                state.update(self.hub_sd, listener={"slots": {"j9": {"role": "qualifier", "state": "running"}}})
        self.run.hook = hook
        self.advance("hubctl")
        self.go(trigger="timer")
        self.assertEqual(self.hub_setups(), [])
        res = self.result()
        step = [s for s in res["steps"] if s["name"] == "install ops-controller (hub)"][0]
        self.assertEqual(step["result"], "deferred")
        self.assertIn("j9", step["detail"])
        self.assertEqual(res["status"], "deferred")

    def test_a09ac6d9_every_pass_reports_the_sibling_instance_to_the_hub_as_its_own_device(self):
        for lane in settings.LANES:
            with self.subTest(lane=lane):
                with open(os.path.join(self.home, ".config", "opsctl-hub", "opsctl", "settings.json"), "w") as f:
                    json.dump({"lane": lane}, f)
                own = Hub()
                own.post_update({"instance": "hub", "status": "ok", "finished_at": "2026-12-17T18:23:00Z"})
                self.clock.t = calendar.timegm((2026, 12, 21, 20, 3, 35))
                for finished in ("2026-12-21T20:03:35Z", "2026-12-21T21:03:35Z"):
                    self.assertEqual(self.go(trigger="timer", make_hub=lambda env, sd: own), 0, self.out.getvalue())
                    kind, _, res = own.sent[-1]
                    self.assertEqual((kind, res["instance"], res["status"], res["finished_at"]),
                                     ("update", "hub", "ok", finished))
                    self.assertEqual(res, updater._read_json(updater.last_file(self.hub_sd)))
                    self.clock.t += 3600
                self.assertEqual(len(own.sent), 3)
        self.assertEqual({r["instance"] for _, _, r in self.hub.sent}, {"default"})

    def test_c1fe0551_nothing_moved_runs_no_setup(self):
        self.assertEqual(self.go(trigger="timer"), 0, self.out.getvalue())
        self.assertEqual(self.hub_setups(), [])

    def test_c1fe0551_adoption_rollback(self):
        before = git(self.hubctl, "rev-parse", "HEAD")
        state.update(self.hub_sd, listener={"slots": {"j1": {"role": "builder", "state": "running", "pid": 77,
                                                             "session_id": "s1"}}})
        lost = []

        def hook(argv):
            if argv[:2] == [self.opsctl, "setup"]:
                lost.append(1)
                state.update(self.hub_sd, listener={"slots": {"j1": {"role": "builder", "state": "dead", "pid": 77,
                                                                     "session_id": "s1"}}})
        self.run.hook = hook
        self.advance("hubctl")
        self.assertEqual(self.go(trigger="timer", alive=lambda pid, sid: pid == 77 and not lost), 1)
        self.assertEqual(git(self.hubctl, "rev-parse", "HEAD"), before)
        self.assertEqual(len(self.hub_setups()), 2)  # the new code, then the rolled-back code
        check = [s for s in self.result()["steps"] if s["name"] == "check listener (hub)"][0]
        self.assertEqual(check["result"], "failed")
        self.assertIn("j1", check["detail"])
        hub_last = updater._read_json(updater.last_file(self.hub_sd))
        self.assertEqual([(r["name"], r["result"]) for r in hub_last["repos"]], [("ops-controller", "rolled_back")])
        self.assertIn("rolled back to", hub_last["repos"][0]["detail"])

    def test_c1fe0551_one_instance_failing_does_not_stop_the_other(self):
        self.run.rc[(self.opsctl, "setup")] = 1
        self.advance("hubctl")
        new = self.advance("tool")
        self.assertEqual(self.go(trigger="timer"), 1)
        self.assertEqual(self.head("tool"), new)
        self.assertIn("step:install ops-controller (hub)", [k for k in json.load(open(
            updater.causes_file(self.sd)))])


if __name__ == "__main__":
    unittest.main()
