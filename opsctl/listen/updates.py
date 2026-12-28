"""Hub "update" commands and the opsctl-update.service unit (docs/update.md); hub "sweep" commands start
opsctl-sweep.service (opsctl/sweep.py), which answers the command with its report."""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

from opsctl import config, instance, ref_delete, settings
from opsctl.ci import without_tokens
from opsctl.claude import Command, parse_repo
from opsctl.connections import RC_NO_ROUTE, RC_QUOTA
from opsctl.hub import HubError
from opsctl.updater import POLL_PREFIX, _read_json, hub_checkouts, installed_file, last_file, main_poll_file, marker_file, merge_queue
from opsctl.listen.common import CMD_BACKOFF, HOLD_MAX, LS_TIMEOUT, MARKER_STALE, MERGE_HOLD_MAX, RUNNING, SWEEP_UNIT, SWEEP_UNIT_OF, UPDATE_POLL, UPDATE_UNIT, _utc


CONN_EVERY = 3600  # hub v3.66: the connections report at most hourly, plus one per re-test command
UNIT_RUNNING = "%s is running" % UPDATE_UNIT
CMD_CLAIMED = "a claimed update command"


class UpdatesMixin:
    """Methods of Listener (opsctl/listener.py); no __init__, no state of its own."""

    def _update_active(self):
        return self.systemctl(["systemctl", "--user", "is-active", UPDATE_UNIT])[1] in RUNNING

    def _update_pending(self, now):
        """Why an update is waiting for builders or running, or None: the unit, a claimed command whose retry is due,
        a marker, or a queued merge whose retry is due. Entries a gave-up pass left behind lapse between retries; the
        marker and queue a hold gave up on hold again only once a new job is queued."""
        if self.systemctl is None:
            return None
        if self._update_active():
            return UNIT_RUNNING
        if os.path.exists(self._pending()) and now >= self.next_cmd:
            return CMD_CLAIMED
        q = merge_queue(self.state_dir)
        ids = [str(e["job_id"]) for e in q]
        if self.hold_gave is not None:
            if set(ids) <= self.hold_gave:
                return None
            self.hold_gave = None
        mf = marker_file(self.state_dir)
        if os.path.exists(mf) and now - os.path.getmtime(mf) > MARKER_STALE:
            self._drop_marker()
            self.log("merge marker lapsed: older than %ds and %s is not running; queued merges are retried"
                     % (MARKER_STALE, UPDATE_UNIT))
        if os.path.exists(mf):
            return "%s for job(s) %s" % (marker_file(self.state_dir), ", ".join(ids) or "none queued")
        if q and now - self.merge_tried.get(ids[0], -CMD_BACKOFF) >= CMD_BACKOFF:
            return "queued merge(s) %s" % ", ".join(ids)
        return None

    def _drop_marker(self):
        try:
            os.remove(marker_file(self.state_dir))
        except FileNotFoundError:
            pass

    def _hold_builders(self, now):
        """True while no new Builder may be claimed; logs why the hold starts and lifts. A hold by a marker or queue
        entry (not a running unit) gives up after HOLD_MAX (MERGE_HOLD_MAX counted from when queue entries alone hold):
        it removes the marker and logs it."""
        why = self._update_pending(now)
        if why and not self.update_hold:
            self.hold_since, self.hold_why = now, why
        if str(why).startswith("queued merge(s)"):
            if self.queue_since is None:
                self.queue_since = now
            since, limit = self.queue_since, MERGE_HOLD_MAX
        else:
            self.queue_since = None
            since, limit = self.hold_since, HOLD_MAX
        if why and self.update_hold and now - since > limit and why not in (UNIT_RUNNING, CMD_CLAIMED):
            self.hold_gave = {str(e["job_id"]) for e in merge_queue(self.state_dir)}
            self._drop_marker()
            self.log("update hold gave up after %ds: %s; marker removed, Builder claims resumed"
                     % (now - since, why))
            self.update_hold = False
            self.queue_since = None
            return False
        if bool(why) != self.update_hold:
            self.update_hold = bool(why)
            self.log("update pending (%s): new Builder claims held" % why if why else
                     "update done or gave up: Builder claims resumed (held %ds for %s)"
                     % (now - self.hold_since, self.hold_why))
        return bool(why)

    def _start_update(self, why):
        # --no-block: a oneshot start would wait for the whole pass (up to hours)
        rc = self.systemctl(["systemctl", "--user", "start", "--no-block", UPDATE_UNIT])[0]
        self.log("update: %s; %s %s" % (why, UPDATE_UNIT, "started" if rc == 0 else "did not start (rc %s)" % rc))

    def _leftover_update(self):
        """A command claimed before a restart whose pass never reported: run it again."""
        if self.systemctl is not None and os.path.exists(self._pending()) and not self._update_active():
            self._start_update("a claimed command has no result yet")

    def _leftover_deletions(self, now):
        """Runs of approved deletions (opsctl/ref_delete.py) that died before the hub had their result, or go on still
        (then the new child ends at once). Looked at when the listener starts and when a command is claimed, never by a
        timer: each costs 3 or 4 hub reads and one clone then."""
        for repair_id, command_id in ref_delete.unfinished(self.state_dir, now):
            self._start_child("branch-repair", command_id, "--repair", repair_id)

    def _commands(self, now):
        if self.systemctl is None or now < self.next_cmd:
            return
        if self._update_active():
            return  # one pass at a time; a command claimed now would get no result from a timer pass
        if os.path.exists(self._pending()):  # its pass ended without a result: run it again, at most hourly
            self.next_cmd = now + CMD_BACKOFF
            self._start_update("a claimed command has no result yet")
            return
        c = self.hub.claim_command()
        if c is False:
            self.next_cmd = now + CMD_BACKOFF
            if not self.cmd_off:
                self.cmd_off = True
                self.log("update: the hub has no command routes yet; asking again hourly")
            return
        self.cmd_off = False
        if not isinstance(c, dict) or not c.get("id"):
            return
        self._leftover_deletions(now)
        from opsctl.settings import write_atomic
        if c.get("kind") == "sweep":
            from opsctl.sweep import pending_file
            write_atomic(pending_file(self.state_dir), json.dumps({"command_id": str(c["id"]),
                                                                   "claimed_at": _utc(now)}) + "\n")
            n = instance.name(self.env)
            unit = SWEEP_UNIT_OF % n if n else SWEEP_UNIT
            rc = self.systemctl(["systemctl", "--user", "start", "--no-block", unit])[0]
            self.log("sweep: command %s; %s %s" % (c["id"], unit, "started" if rc == 0 else "did not start (rc %s)" % rc))
            return
        if c.get("kind") == "connections":
            self.conn_cmd = str(c["id"])  # _connections starts its report child (one at a time)
            return
        if c.get("kind") == "claude_login":
            self._claude_login(str(c["id"]))
            return
        if c.get("kind") == "mcp_login":
            self._claude_login(str(c["id"]), "--server", str(c.get("connection")))
            return
        if c.get("kind") == "credential":
            self._start_child("credential-receive", str(c["id"]), "--device", str(c.get("device_id")), "--name", str(c.get("connection")))
            return
        if c.get("kind") == "branch_repair":
            self._start_child("branch-repair", str(c["id"]), "--repair", str((c.get("branch_repair") or {}).get("id")))
            return
        if c.get("kind") != "update":
            self.log("update: command %s of unknown kind %r ignored" % (c.get("id"), c.get("kind")))
            return
        write_atomic(self._pending(), json.dumps({"command_id": str(c["id"]), "claimed_at": _utc(now)}) + "\n")
        self._start_update("command %s" % c["id"])

    def _retry(self, now):
        """Starts the update unit once per retry.next_at in the default instance's last.json (the pass that covers
        every instance of this OS user), once it has passed and no pass runs (docs/update.md Retry and timer). Reads
        only the local file."""
        if self.systemctl is None:
            return
        sd = instance.sibling_state_dirs(self.env)[0] if instance.name(self.env) else self.state_dir
        try:
            with open(last_file(sd)) as f:
                at = (json.load(f).get("retry") or {}).get("next_at")
        except (OSError, ValueError, AttributeError):
            return
        if not isinstance(at, str) or at == self.retried or at > _utc(now) or self._update_active():
            return
        self.retried = at
        self._start_update("retry due at %s" % at)

    def _main_poll(self, now):
        """Every UPDATE_POLL the default instance queues a merge pass (job id main:<owner/name>@<sha7>) for each hub
        repo checkout here whose remote default branch differs from its HEAD and its installed stamp: a merge no job
        here held. Reads `git ls-remote` only (4 per poll, about 1150 a day); never fetches, the pass pulls. The same
        sha is queued again at most hourly (a pull that cannot fast-forward, a move that was rolled back)."""
        if self.poll_git is None or self.systemctl is None or instance.name(self.env) or now < self.main_next:
            return
        self.main_next = now + UPDATE_POLL
        if self._update_active():
            return
        home = self.env.get("HOME") or os.path.expanduser("~")
        found = [(p, k) for p, k in hub_checkouts(config.HERE, home) if os.path.exists(os.path.join(p, ".git"))]
        with ThreadPoolExecutor(max_workers=4) as ex:
            heads = list(ex.map(self._main_head, [p for p, _ in found]))
        stamps, queued = _read_json(installed_file(self.state_dir)), _read_json(main_poll_file(self.state_dir))
        for (path, kind), got in zip(found, heads):
            if got is None:
                continue
            if isinstance(got, str):
                if self.main_err.get(path) != got:
                    self.log("main poll: %s: %s" % (path, got))
                self.main_err[path] = got
                continue
            self.main_err.pop(path, None)
            slug, head, remote = got
            last = queued.get(slug)
            if remote in (head, stamps.get(kind)) or last and last[0] == remote and now - last[1] < CMD_BACKOFF:
                continue
            queued[slug] = [remote, now]
            merge_queue(self.state_dir, add={"job_id": "%s%s@%s" % (POLL_PREFIX, slug, remote[:7]), "repos": [slug],
                                             "merged_at": _utc(now), "queued_at": now})
            settings.write_atomic(main_poll_file(self.state_dir), json.dumps(queued) + "\n", 0o600)
            self.log("main poll: %s is at %s on GitHub; an update pass is queued" % (slug, remote[:7]))

    def _main_head(self, path):
        """(slug, HEAD, the remote default branch's sha) of the checkout at path, None when it is not on that branch
        or a devops/ one (the pass would skip it) or already has that sha, or why not (one line)."""
        try:
            rc, url = self.poll_git(path, ["config", "--get", "remote.origin.url"])
            slug = parse_repo(url) if rc == 0 else None
            if not slug:
                return "no GitHub origin"
            rc, ref = self.poll_git(path, ["symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD"])
            branch = ref[len("origin/"):] if rc == 0 and ref.startswith("origin/") else "main"
            cur = self.poll_git(path, ["rev-parse", "--abbrev-ref", "HEAD"])[1]
            if cur != branch and not cur.startswith("devops/"):
                return None
            head = self.poll_git(path, ["rev-parse", "HEAD"])[1]
            rc, out = self.poll_git(path, ["ls-remote", "origin", "refs/heads/" + branch], slug)
            if rc != 0 or not out.split():
                return "git ls-remote origin refs/heads/%s exit %d: %s" % (
                    branch, rc, out[:200] or ("no such branch" if rc == 0 else "no output"))
            remote = out.split()[0]
            if remote != head and self.poll_git(path, ["merge-base", "--is-ancestor", remote, "HEAD"])[0] == 0:
                return None
        except Exception as e:  # noqa: BLE001 account trouble, a timeout: logged, the next poll tries again
            return "%s: %s" % (type(e).__name__, " ".join(str(e).split())[:200])
        return slug, head, remote

    def _claude_login(self, command_id, *more):
        h = self._start_child("claude-login", command_id, *more)
        if h and not more:
            self.login_handle = h

    def _start_child(self, name, command_id, *more):
        """Starts `opsctl <name>` for a claimed command (more: its other arguments) as a detached child, as it can wait
        minutes for the owner: its handle, or None. The hub allows one active command per device; only a leftover deletion
        (_leftover_deletions) can run beside its child."""
        argv = [sys.executable, "-m", "opsctl", name, "--command", command_id, *more]
        try:
            h = self.launcher.launch(Command(argv=argv, cwd=config.HERE, stdin=""), dict(self.env))
            self.log("%s: command %s started" % (name, command_id))
            return h
        except Exception as e:  # noqa: BLE001 the hub times the command out
            self.log("%s: not started: %s" % (name, e))
            return None

    def _connections(self, now):
        """Starts `opsctl connections --report` as a detached child: hourly, or for a claimed connections command,
        never while one runs. The probes take tens of seconds, so the listener never runs them itself."""
        if not self.conn_on:
            return
        h = self.conn_handle
        if h is not None:
            rc = h.poll()
            if rc is None:
                return
            self.conn_handle = None
            if rc == RC_NO_ROUTE:
                if not self.conn_off:
                    self.conn_off = True
                    self.log("connections: the hub has no /connections route yet; asking again hourly")
            elif rc == RC_QUOTA:
                self.conn_hold = self.conn_next = now + HubError("", 503).quota_wait(now)
            else:
                self.conn_off = False
                if rc != 0:
                    self.log("connections: report exit %s (log %s)" % (rc, getattr(h, "out_path", None)))
        if now < self.conn_hold or (now < self.conn_next and not self.conn_cmd):
            return
        argv = [sys.executable, "-m", "opsctl", "connections", "--report"]
        if self.conn_cmd:
            argv += ["--command", self.conn_cmd]
        self.conn_cmd, self.conn_next = None, max(self.conn_next, now + CONN_EVERY)
        try:
            self.conn_handle = self.launcher.launch(Command(argv=argv, cwd=config.HERE, stdin=""), dict(self.env))
        except Exception as e:  # noqa: BLE001 the next hourly run tries again
            self.log("connections: report not started: %s" % e)


def poll_git(account_env, env, run=subprocess.run):
    """The main poll's git: (path, args, slug=None) -> (rc, stdout); with slug, as that repo's GitHub account
    (account_env(slug): its env overlay, ci.Gh.env_for, whose token cache the CI watch shares)."""
    base = without_tokens(env)

    def git(path, args, slug=None):
        e = dict(base, GIT_TERMINAL_PROMPT="0", **(account_env(slug) if slug else {}))
        p = run(["git", *args], cwd=path, env=e, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                timeout=LS_TIMEOUT)
        return p.returncode, (p.stdout or "").strip()
    return git


def _systemctl(argv):
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    return p.returncode, (p.stdout or "").strip()
