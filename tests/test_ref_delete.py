"""Hub v3.111: a deletion the owner approved removes one branch or deleted/ tag, after a checked backup, and nothing on
this device pushes the commits again."""
import fcntl
import glob
import hashlib
import io
import json
import os
import shutil
import stat
import time
from unittest import mock

from opsctl import branch_repair, sweep
from opsctl.hub import CliHub, HubError
from tests import test_cleaner, test_sweep
from tests.fakes import FakeHandle, git
from tests.test_branch_repair import BRANCH, JOB, REPO, RepairCase
from tests.test_connections_report import Case as ListenerCase

try:
    from opsctl import ref_delete
except ImportError:  # red: the module does not exist yet
    ref_delete = None

HEAD, TAG = "refs/heads/" + BRANCH, "refs/tags/deleted/ops/old/2026-12-27"
RID, CMD = "22222222-3333-4444-8555-666666666666", "33333333-4444-4555-8666-777777777777"
# Stands in front of git: writes each call to git.jsonl and sources before-<subcommand> and after-<subcommand>.
FAKE_GIT = """#!/bin/sh
here='%s'
sub=other
for a in "$@"; do case "$a" in push|bundle|ls-remote|fsck|clone) sub=$a; break;; esac; done
printf '%%s\\n' "$*" >> "$here/git.log"
[ -f "$here/before-$sub" ] && . "$here/before-$sub"
'%s' "$@"
rc=$?
[ -f "$here/after-$sub" ] && . "$here/after-$sub"
exit $rc
"""


class DeleteHub:
    """Holds one approved deletion, as the hub shows it to its device; error: what the result call answers."""

    def __init__(self, request, error=None, repos=(REPO,)):
        self.request, self.results, self.error, self.repos = request, [], error, list(repos)

    def branch_repair(self, rid):
        return self.request

    def job(self, jid):
        return {"id": jid, "repo": self.repos[0], "related_repos": self.repos[1:]}

    def branch_repair_result(self, rid, state, note, **backup):
        if self.error:
            raise self.error
        self.results.append((rid, state, note, backup))


class DeleteCase(RepairCase):
    def setUp(self):
        super().setUp()
        self.assertIsNotNone(ref_delete, "opsctl.ref_delete is missing")
        self.sd = self.env["OPSCTL_STATE_DIR"]
        self.git("tag", TAG[len("refs/tags/"):], self.three)
        self.git("push", "-q", "origin", TAG)
        path = os.path.join(self.bin, "git")
        real = shutil.which("git")
        with open(path, "w") as f:
            f.write(FAKE_GIT % (self.bin, real))
        os.chmod(path, stat.S_IRWXU)

    def hook(self, name, script):
        with open(os.path.join(self.bin, name), "w") as f:
            f.write(script + "\n")

    def unhook(self, name):
        os.remove(os.path.join(self.bin, name))

    def pushes(self):
        with open(os.path.join(self.bin, "git.log")) as f:
            return [x.split(" ", 2)[2] for x in f.read().splitlines() if x.startswith("--git-dir ") and " push " in x]

    def facts(self, **over):
        f = {"id": RID, "kind": "delete", "state": "running", "command_id": CMD, "job_id": JOB, "repo": REPO, "ref": HEAD,
             "tip": self.three, "commit": self.three}
        return dict(f, **over)

    def main(self, hub, command=CMD):
        self.err = io.StringIO()
        return branch_repair.main(["--command", command, "--repair", RID], env=self.env, hub=hub, err=self.err,
                                  url=lambda repo: self.remote)

    def go(self, **over):
        """(state, note, backup) the hub got."""
        hub = DeleteHub(self.facts(**over))
        rc = self.main(hub)
        self.assertEqual(os.listdir(self.tmp), [], "a clone was left behind")
        self.assertEqual(len(hub.results), 1, self.err.getvalue())
        (rid, state, note, backup), = hub.results
        self.assertEqual((rid, rc), (RID, 0 if state == "done" else 1))
        self.assertEqual(bool(backup), state == "done")
        self.assertEqual(self.runs(), [])
        return state, note, backup

    def backups(self):
        return glob.glob(os.path.join(self.sd, "ref-backups", "*.bundle*"))

    def runs(self):
        return glob.glob(os.path.join(self.sd, "ref-backups", "*.run"))

    def refused(self, state, says, /, **over):
        before = self.refs()
        got = self.go(**over)
        self.assertEqual(got[0], state, got)
        self.assertIn(says, got[1])
        self.assertEqual(self.refs(), before)

    def restored(self, backup, ref):
        """What the backup gives back for ref in an empty repo."""
        d = os.path.join(self.dir, "restored.git")
        shutil.rmtree(d, ignore_errors=True)
        self.git("init", "-q", "--bare", d)
        self.git("--git-dir", d, "fetch", "-q", backup["backup_path"], "%s:%s" % (ref, ref))
        self.git("--git-dir", d, "fsck")
        return self.git("--git-dir", d, "rev-parse", ref)


class DeleteTest(DeleteCase):
    def test_a_branch_goes_alone_after_a_checked_backup(self):
        before = self.refs()
        state, note, backup = self.go()
        self.assertEqual(state, "done", note)
        self.assertNotIn("[redacted]", note)
        before.pop(HEAD)
        self.assertEqual(self.refs(), before)
        self.assertEqual(self.pushes(), ["push -q --porcelain --force-with-lease=%s:%s origin :%s" % (HEAD, self.three, HEAD)])
        self.assertEqual(self.restored(backup, HEAD), self.three)
        with open(backup["backup_path"], "rb") as f:
            self.assertEqual(hashlib.sha256(f.read()).hexdigest(), backup["backup_sha256"])

    def test_a_deleted_tag_goes_alone(self):
        before = self.refs()
        state, note, backup = self.go(ref=TAG)
        self.assertEqual(state, "done", note)
        before.pop(TAG)
        self.assertEqual(self.refs(), before)
        self.assertEqual(self.restored(backup, TAG), self.three)

    def test_an_annotated_tag_is_bound_by_its_own_object(self):
        ref = "refs/tags/deleted/ops/old/2026-12-26"
        self.git("tag", "-a", "-m", "x", ref[len("refs/tags/"):], self.three)
        self.git("push", "-q", "origin", ref)
        obj = self.git("rev-parse", ref)
        self.assertNotEqual(obj, self.three)
        self.refused("outdated", obj[:12], ref=ref)
        self.refused("failed", "commit", ref=ref, tip=obj, commit=self.two)
        state, note, backup = self.go(ref=ref, tip=obj)
        self.assertEqual(state, "done", note)
        self.assertNotIn(ref, self.refs())
        self.assertEqual(self.restored(backup, ref), obj)

    def test_only_this_user_can_read_the_backup_and_the_list(self):
        old = os.umask(0)
        self.addCleanup(os.umask, old)
        path = self.go()[2]["backup_path"]
        self.assertTrue(path.startswith(self.sd + os.sep))
        mode = lambda p: stat.S_IMODE(os.stat(p).st_mode)
        self.assertEqual((mode(os.path.dirname(path)), mode(path), mode(ref_delete.removed_file(self.sd))),
                         (0o700, 0o600, 0o600))

    def test_a_moved_ref_stays(self):
        self.refused("outdated", self.three[:12], tip=self.two, commit=self.two)

    def test_a_ref_that_moves_between_the_check_and_the_push_stays(self):
        self.hook("before-push", "git --git-dir '%s' update-ref '%s' %s" % (self.remote, HEAD, self.two))
        state, note, _ = self.go()
        self.assertEqual((state, self.refs()[HEAD]), ("outdated", self.two), note)
        self.assertEqual(len(self.backups()), 1, "the commit may be gone from GitHub, so its backup stays")
        self.assertIn("in ref-backups on this device", note)  # the hub cuts a full path out of a note

    def test_a_backup_that_does_not_check_out_stops_the_deletion(self):
        parts = os.path.join(self.sd, "ref-backups", "*")
        for name, script in (("after-bundle", "for f in %s; do case $f in *.run) ;; *) truncate -s -40 $f;; esac; done" % parts),
                             ("after-bundle", "rc=1"), ("after-fsck", "rc=1")):
            with self.subTest(script=script):
                self.hook(name, script)
                self.refused("failed", "")
                self.assertEqual(self.pushes(), [])
                self.unhook(name)
        self.assertEqual(glob.glob(os.path.join(self.sd, "ref-backups", "*")), [], "a bad backup was left behind")

    def test_the_default_branch_and_other_refs_are_refused(self):
        self.git("push", "-q", "origin", "%s:refs/heads/trunk" % self.three, "%s:refs/heads/master" % self.three,
                 "%s:refs/tags/v1" % self.three, "%s:refs/notes/x" % self.three)
        self.git("--git-dir", self.remote, "symbolic-ref", "HEAD", "refs/heads/trunk")
        for ref in ("refs/heads/trunk", "refs/heads/main", "refs/heads/master", "refs/tags/v1", "refs/notes/x",
                    "refs/heads/*", "refs/tags/deleted/*", "refs/tags/deleted/../v1", BRANCH, ""):
            with self.subTest(ref=ref):
                self.refused("failed", "never deleted", ref=ref)
        self.assertEqual(self.pushes(), [])

    def test_a_repo_that_is_not_one_of_the_jobs_is_refused(self):
        before, hub = self.refs(), DeleteHub(self.facts(), repos=("me/other", "me/third"))
        self.assertEqual(self.main(hub), 1)
        self.assertEqual((hub.results[0][1], self.refs()), ("failed", before))
        hub = DeleteHub(self.facts(), repos=("me/other", "Me/App"))
        self.assertEqual(self.main(hub), 0)

    def test_a_push_github_refuses_is_a_failure_with_its_reason(self):
        path = os.path.join(self.remote, "hooks", "pre-receive")
        with open(path, "w") as f:
            f.write("#!/bin/sh\necho protected branch >&2\nexit 1\n")
        os.chmod(path, stat.S_IRWXU)
        self.refused("failed", "protected branch")
        self.assertEqual(self.backups(), [], "nothing was deleted, so no backup stays")

    def test_only_a_request_the_owner_approved_for_this_command_deletes(self):
        before = self.refs()
        asked = [self.facts(state=x) for x in ("open", "declined", "done", "failed", "outdated", None)]
        for request in asked + [self.facts(command_id="other"), self.facts(command_id=None), self.facts(id="other")]:
            with self.subTest(request=str(request)[:90]):
                hub = DeleteHub(request)
                self.assertEqual(self.main(hub), 1)
                self.assertEqual((self.refs(), hub.results, self.runs()), (before, [], []))


class RetryTest(DeleteCase):
    def lost(self, **over):
        """A run that deleted the ref and never got its result to the hub."""
        hub = DeleteHub(self.facts(**over), HubError("no answer"))
        self.assertEqual(self.main(hub), 1)
        self.assertNotIn(HEAD, self.refs())
        self.assertEqual([os.path.basename(p) for p in self.runs()], ["%s@%s.run" % (RID, CMD)])

    def test_a_run_that_died_after_the_push_is_finished(self):
        self.lost()
        pushed = self.pushes()
        state, note, backup = self.go()
        self.assertEqual((state, self.restored(backup, HEAD)), ("done", self.three), note)
        self.assertEqual(self.pushes(), pushed)

    def test_it_is_finished_too_once_the_hub_gave_up_waiting(self):
        self.lost()
        self.assertEqual(self.go(state="failed", lost=True)[0], "done")

    def test_a_ref_that_is_gone_without_a_good_backup_is_a_failure(self):
        self.lost()
        path, = glob.glob(os.path.join(self.sd, "ref-backups", "*.bundle"))
        os.truncate(path, 100)
        self.assertEqual(self.go()[0], "failed")
        os.remove(path)
        self.assertEqual(self.go()[0], "failed")
        self.git("branch", "-f", BRANCH, self.two)
        self.git("bundle", "create", "-q", path, HEAD)
        self.assertEqual(self.go()[0], "failed", "a backup of another commit")

    def test_an_ended_request_never_pushes(self):
        self.lost()
        self.git("push", "-q", "origin", BRANCH)
        pushed = self.pushes()
        self.refused("failed", "nothing was deleted", state="failed")
        self.assertEqual(self.pushes(), pushed)

    def test_a_run_that_cannot_see_whether_the_ref_is_gone_reports_nothing_yet(self):
        self.hook("after-push", "echo 'rc=1' > '%s/after-ls-remote'" % self.bin)
        hub = DeleteHub(self.facts())
        self.assertEqual((self.main(hub), hub.results, len(self.runs())), (1, [], 1))
        self.hook("before-clone", "exit 1")
        self.assertEqual((self.main(hub), hub.results, len(self.runs())), (1, [], 1))
        self.unhook("before-clone")
        self.unhook("after-ls-remote")
        self.assertEqual(self.go()[0], "done")

    def test_a_push_that_ends_without_a_clear_answer_keeps_the_backup(self):
        """GitHub may carry out a deletion after the connection broke."""
        for rc in (1, 127, 128):
            with self.subTest(rc=rc):
                self.hook("before-push", "exit %d" % rc)
                hub = DeleteHub(self.facts())
                self.assertEqual((self.main(hub), hub.results, len(self.runs()), len(self.backups())), (1, [], 1, 1))
                self.assertIn(HEAD, self.refs())
        self.git("--git-dir", self.remote, "update-ref", "-d", HEAD)
        self.assertEqual(self.go()[0], "done")

    def unclear(self):
        """A run whose push had no clear answer: GitHub still has the ref and may yet delete it."""
        self.hook("before-push", "exit 128")
        self.assertEqual(self.main(DeleteHub(self.facts())), 1)
        self.unhook("before-push")

    def test_a_retry_never_removes_the_backup_of_an_earlier_unclear_push(self):
        self.unclear()
        self.refused("failed", "in ref-backups on this device", state="failed")
        self.assertEqual(len(self.backups()), 1, "the approval is over")
        self.unclear()
        self.git("--git-dir", self.remote, "config", "receive.denyDeletes", "true")
        self.refused("failed", "in ref-backups on this device")
        self.assertEqual(len(self.backups()), 1, "GitHub rejected the second push")

    def test_a_retry_that_fails_before_its_push_leaves_the_unclear_one_open(self):
        self.unclear()
        self.hook("after-bundle", "rc=1")
        hub = DeleteHub(self.facts())
        self.assertEqual((self.main(hub), hub.results, len(self.runs()), len(self.backups())), (1, [], 1, 1))

    def test_files_of_a_killed_run_do_not_stop_the_next_one(self):
        folder = os.path.join(self.sd, "ref-backups")
        os.makedirs(folder)
        for end in (".part", ".part.lock"):
            open(os.path.join(folder, RID + ".bundle" + end), "w").close()
        self.assertEqual(self.go()[0], "done")
        self.assertEqual(len(self.backups()), 1)

    def test_a_new_backup_that_is_not_good_leaves_the_unclear_push_open(self):
        self.unclear()
        self.hook("after-fsck", "rc=1")
        hub = DeleteHub(self.facts())
        self.assertEqual((self.main(hub), hub.results, len(self.runs()), len(self.backups())), (1, [], 1, 1))

    def test_every_failure_after_an_unclear_push_names_the_backup(self):
        self.unclear()
        hub = DeleteHub(self.facts(), repos=("me/other",))
        self.assertEqual(self.main(hub), 1)
        (_, state, note, _), = hub.results
        self.assertEqual((state, len(self.backups())), ("failed", 1))
        self.assertIn("in ref-backups on this device", note)

    def test_a_check_cut_short_by_the_device_is_not_a_bad_backup(self):
        self.lost()
        for script in ("echo 'fatal: No space left on device' >&2; rc=128", "kill -9 $$"):
            with self.subTest(script=script):
                self.hook("after-fsck", script)
                hub = DeleteHub(self.facts())
                self.assertEqual((self.main(hub), hub.results, len(self.runs())), (1, [], 1))
        self.unhook("after-fsck")
        self.assertEqual(self.go()[0], "done")

    def test_a_backup_saved_just_before_an_error_goes_again(self):
        real = ref_delete._sync

        def sync(path):
            if os.path.isdir(path):
                raise OSError("io")
            real(path)
        with mock.patch.object(ref_delete, "_sync", sync):
            self.refused("failed", "io")
        self.assertEqual((self.pushes(), self.backups()), ([], []))

    def test_a_ref_name_is_not_taken_for_a_rejection(self):
        self.hook("before-push", r"printf '!\t:refs/heads/x-rejected]\t[remote failure]\n'; exit 1")
        self.assertEqual(self.main(DeleteHub(self.facts())), 1)
        self.assertEqual((len(self.runs()), len(self.backups())), (1, 1))

    def test_a_killed_bundle_leaves_no_lock_file(self):
        self.hook("after-bundle", "for a in \"$@\"; do case $a in *.part) touch $a.lock;; esac; done; rc=1")
        self.refused("failed", "bundle")
        self.assertEqual(self.backups(), [])

    def test_a_ref_made_again_before_the_retry_leaves_the_backup_named(self):
        self.lost()
        self.git("--git-dir", self.remote, "update-ref", HEAD, self.two)
        state, note, _ = self.go()
        self.assertEqual((state, len(self.backups())), ("outdated", 1))
        self.assertIn("in ref-backups on this device", note)

    def test_a_run_that_ends_while_the_leftovers_are_listed_is_skipped(self):
        self.lost()
        with mock.patch.object(ref_delete.os.path, "getmtime", side_effect=FileNotFoundError):
            self.assertEqual(ref_delete.unfinished(self.sd, time.time()), [])

    def test_a_result_the_hub_refuses_is_not_sent_again(self):
        self.assertEqual(self.main(DeleteHub(self.facts(), HubError("over", 409))), 1)
        self.assertEqual(self.runs(), [])

    def test_a_request_that_ends_while_the_backup_is_made_is_not_pushed(self):
        hub = DeleteHub(None)
        hub.branch_repair = mock.Mock(side_effect=[self.facts(), self.facts(), self.facts(state="failed")])
        before = self.refs()
        self.assertEqual(self.main(hub), 1)
        self.assertEqual((self.refs(), self.pushes(), hub.results[0][1]), (before, [], "failed"))
        self.assertEqual(ref_delete.removed(self.sd, self.env), set(), "nothing went, so nothing is listed")
        self.assertEqual(self.backups(), [], "nothing was deleted, so no backup stays")

    def test_a_retry_reads_the_hub_three_times(self):
        self.lost()
        hub = DeleteHub(self.facts())
        with mock.patch.object(hub, "branch_repair", wraps=hub.branch_repair) as repair, \
                mock.patch.object(hub, "job", wraps=hub.job) as job:
            self.main(hub)
        self.assertEqual((repair.call_count, job.call_count), (2, 1))

    def test_a_run_that_another_one_finished_meanwhile_ends_quietly(self):
        hub = DeleteHub(self.facts())
        result = hub.branch_repair_result

        def finished(*a, **kw):
            result(*a, **kw)
            os.remove(self.runs()[0])
        with mock.patch.object(hub, "branch_repair_result", finished):
            self.assertEqual(self.main(hub), 0)

    def test_a_backup_that_cannot_be_checked_now_is_checked_later(self):
        self.lost()
        hub, tmp = DeleteHub(self.facts()), ref_delete.tempfile.TemporaryDirectory
        full = [tmp(prefix="opsctl-repair-"), OSError(28, "No space left on device")]
        with mock.patch.object(ref_delete.tempfile, "TemporaryDirectory", side_effect=full):
            self.assertEqual((self.main(hub), hub.results, len(self.runs())), (1, [], 1))
        self.assertEqual(self.go()[0], "done")

    def test_two_runs_never_overlap(self):
        os.makedirs(os.path.join(self.sd, "ref-backups"))
        with open(os.path.join(self.sd, "ref-backups", "%s@%s.run" % (RID, CMD)), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            before, hub = self.refs(), DeleteHub(self.facts())
            self.assertEqual((self.main(hub), hub.results, self.refs()), (1, [], before))

    def test_the_result_carries_the_backup(self):
        hub = CliHub(cli="ops-hub", env={})
        with mock.patch.object(hub, "_ok", return_value=(200, {})) as ok:
            hub.branch_repair_result("r1", "done", "n", backup_path="/b", backup_sha256="0")
        ok.assert_called_once_with("POST", "/branch-repairs/r1/result",
                                   {"state": "done", "note": "n", "backup_path": "/b", "backup_sha256": "0"})


class RemovedTest(DeleteCase):
    def test_the_list_holds_the_commit_and_what_no_other_ref_has(self):
        self.go()
        self.assertEqual(ref_delete.removed(self.sd, self.env), {self.three}, "`other` still has one and two")
        self.git("push", "-q", "origin", ":other")
        self.go(ref=TAG)
        self.assertEqual(ref_delete.removed(self.sd, self.env), {self.one, self.two, self.three})

    def test_a_commit_that_stays_on_the_default_branch_is_not_listed(self):
        self.git("push", "-q", "origin", "%s:refs/heads/landed" % self.m2)
        self.assertEqual(self.go(ref="refs/heads/landed", tip=self.m2, commit=self.m2)[0], "done")
        self.assertEqual(ref_delete.removed(self.sd, self.env), set())

    def test_the_other_instances_of_this_user_know_it(self):
        self.go()
        env = {"HOME": self.dir, "OPSCTL_STATE_DIR": os.path.join(self.dir, ".local", "state", "opsctl-hub")}
        self.assertEqual(ref_delete.removed(env["OPSCTL_STATE_DIR"], env), set())
        shutil.copytree(self.sd, os.path.join(self.dir, ".local", "state", "opsctl"))
        self.assertIn(self.three, ref_delete.removed(env["OPSCTL_STATE_DIR"], env))


def listed(sd, *shas):
    with open(ref_delete.removed_file(sd), "w") as f:
        f.write("".join(s + "\n" for s in shas))


class CleanerTest(test_cleaner.Case):
    def stale(self, jid="j9"):
        wt = self.worktree(jid, 30)
        return wt, test_cleaner.out(wt, "rev-parse", "HEAD")

    def tags(self):
        return test_cleaner.out(self.origin, "for-each-ref", "refs/tags")

    def test_a_removed_commit_is_not_tagged_again_and_its_branch_stays(self):
        _, tip = self.stale()
        listed(self.sd, tip)
        r, text = self.clean()
        self.assertEqual(self.tags(), "")
        self.assertTrue(self.remote_has("refs/heads/ops/j9"))
        self.assertNotEqual(test_cleaner.out(self.clone, "branch", "--list", "ops/j9"), "")
        self.assertIn("approved deletion", text)

    def test_nor_is_a_branch_that_contains_one(self):
        wt, tip = self.stale()
        self.commit(wt, "later", 30)
        git(wt, "push", "-q", "origin", "ops/j9")
        listed(self.sd, tip)
        self.clean()
        self.assertEqual(self.tags(), "")

    def test_a_stale_local_tag_is_not_pushed_again(self):
        _, tip = self.stale()
        git(self.clone, "tag", "deleted/ops/j9/" + time.strftime("%Y-%m-%d", time.gmtime(self.now)), tip)
        listed(self.sd, tip)
        self.clean()
        self.assertEqual(self.tags(), "")

    def test_a_local_tag_at_a_removed_commit_is_not_pushed_for_another_tip(self):
        wt, tip = self.stale()
        git(self.clone, "tag", "deleted/ops/j9/" + time.strftime("%Y-%m-%d", time.gmtime(self.now)), tip)
        listed(self.sd, tip)
        git(wt, "reset", "-q", "--hard", "origin/main")
        self.commit(wt, "clean", 30)
        git(wt, "push", "-q", "--force", "origin", "ops/j9")
        clean = test_cleaner.out(wt, "rev-parse", "HEAD")
        self.clean()
        self.assertEqual([x.split()[0] for x in self.tags().splitlines()], [clean])

    def test_other_branches_are_tagged_as_before(self):
        self.stale()
        listed(self.sd, "f" * 40)
        self.clean()
        self.assertIn("refs/tags/deleted/ops/j9/", self.tags())
        self.assertFalse(self.remote_has("refs/heads/ops/j9"))

    def test_the_backups_stay(self):
        path = os.path.join(self.sd, "ref-backups", "r1.bundle")
        os.makedirs(os.path.dirname(path))
        open(path, "w").close()
        test_sweep.age(os.path.dirname(path), 400, self.now)
        self.clean()
        self.assertTrue(os.path.exists(path))


class SweepTest(test_sweep.GitHubTest):
    """The sweep has no clone: GitHub's compare says what the branch holds that the default branch lacks."""

    def compare(self, *shas):
        with open(os.path.join(self.gh.dir, "api.json")) as f:
            api = json.load(f)
        api["repos/%s/compare/HEAD...sha-feat-x" % test_sweep.REPO] = {"commits": [{"sha": s} for s in shas]}
        self.gh.set("api.json", json.dumps(api))

    def touched(self):
        return [p for _, p in self.writes() if p.endswith(("/git/refs", "/feat-x"))]

    def test_a_removed_commit_is_not_tagged_again_and_its_branch_stays(self):
        listed(self.sd, "a" * 40)
        self.compare("b" * 40, "a" * 40)
        self.sweep(env=self.env)
        self.assertEqual(self.touched(), [])
        self.assertIn("approved deletion", self.out.getvalue())

    def test_a_branch_it_cannot_compare_stays(self):
        listed(self.sd, "a" * 40)
        with mock.patch.object(sweep, "MAX_ITEMS", 100):
            self.compare(*["b" * 40] * 101)
            self.sweep(env=self.env)
        self.assertEqual(self.touched(), [])

    def test_other_branches_are_tagged_as_before(self):
        listed(self.sd, "a" * 40)
        self.compare("b" * 40)
        self.sweep(env=self.env)
        self.assertEqual(len(self.touched()), 2)

    def test_the_backups_stay(self):
        path = os.path.join(self.sd, "ref-backups", "r1.bundle")
        os.makedirs(os.path.dirname(path))
        open(path, "w").close()
        test_sweep.age(os.path.dirname(path), 400, self.now)
        self.sweep(env=self.env)
        self.assertTrue(os.path.exists(path))


class ListenerTest(ListenerCase):
    def leftover(self, name, age=0):
        path = os.path.join(self.sd, "ref-backups", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "w").close()
        os.utime(path, (self.w.now - age,) * 2)

    def children(self):
        argvs = [x.argv for x, _ in self.launcher.launched if "branch-repair" in x.argv]
        return [a[a.index("branch-repair"):] for a in argvs]

    def test_a_run_without_a_result_starts_again_at_start_and_with_a_claimed_command_only(self):
        self.leftover("%s@%s.run" % (RID, CMD))
        self.launcher.add(*[FakeHandle(rc=0) for _ in range(60)])
        again = ["branch-repair", "--command", CMD, "--repair", RID]
        self.run_for(86400)
        self.assertEqual(self.children(), [again])
        self.w.create_commands(["d1"], kind="connections")
        self.run_for(3600)
        self.assertEqual(self.children(), [again, again])

    def test_a_claimed_deletion_starts_one_run_of_its_own(self):
        self.leftover("%s@%s.run" % (RID, CMD))
        self.launcher.add(*[FakeHandle(rc=0) for _ in range(9)])
        self.run_for(30)
        self.w.create_commands(["d1"], kind="branch_repair")
        self.w.commands[-1]["branch_repair"] = {"id": JOB}
        self.run_for(120)
        self.assertEqual([a[-1] for a in self.children()], [RID, RID, JOB])

    def test_a_device_that_was_off_for_days_still_finishes_it(self):
        self.leftover("%s@%s.run" % (RID, CMD), age=5 * 86400)
        self.launcher.add(*[FakeHandle(rc=0) for _ in range(9)])
        self.run_for(120)
        self.assertEqual(len(self.children()), 1)

    def test_an_old_one_and_the_backups_start_nothing(self):
        self.leftover("%s@%s.run" % (RID, CMD), age=8 * 86400)
        self.leftover(RID + ".bundle")
        self.launcher.add(*[FakeHandle(rc=0) for _ in range(9)])
        self.run_for(120)
        self.assertEqual(self.children(), [])
