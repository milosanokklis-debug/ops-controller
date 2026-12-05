"""Hub "update" commands and the opsctl-update.service unit (docs/update.md); hub "sweep" commands start
opsctl-sweep.service (opsctl/sweep.py), which answers the command with its report."""
import json
import os

from opsctl import instance
from opsctl.updater import marker_file, merge_queue
from opsctl.listen.common import CMD_BACKOFF, RUNNING, SWEEP_UNIT, SWEEP_UNIT_OF, UPDATE_UNIT, _utc


class UpdatesMixin:
    """Methods of Listener (opsctl/listener.py); no __init__, no state of its own."""

    def _update_active(self):
        return self.systemctl(["systemctl", "--user", "is-active", UPDATE_UNIT])[1] in RUNNING

    def _update_pending(self, now):
        """An update is waiting for builders or running: the unit, a claimed command whose retry is due, a
        marker, or a queued merge whose retry is due. Entries a gave-up pass left behind lapse between retries."""
        if self.systemctl is None:
            return False
        if self._update_active() or os.path.exists(marker_file(self.state_dir)):
            return True
        if os.path.exists(self._pending()) and now >= self.next_cmd:
            return True
        q = merge_queue(self.state_dir)
        return bool(q) and now - self.merge_tried.get(str(q[0]["job_id"]), -CMD_BACKOFF) >= CMD_BACKOFF

    def _hold_builders(self, now):
        """True while no new Builder may be claimed; logs when the hold starts and when it lifts."""
        hold = self._update_pending(now)
        if hold != self.update_hold:
            self.update_hold = hold
            self.log("update pending: new Builder claims held" if hold else "update done or gave up: Builder claims resumed")
        return hold

    def _start_update(self, why):
        # --no-block: a oneshot start would wait for the whole pass (up to hours)
        rc = self.systemctl(["systemctl", "--user", "start", "--no-block", UPDATE_UNIT])[0]
        self.log("update: %s; %s %s" % (why, UPDATE_UNIT, "started" if rc == 0 else "did not start (rc %s)" % rc))

    def _leftover_update(self):
        """A command claimed before a restart whose pass never reported: run it again."""
        if self.systemctl is not None and os.path.exists(self._pending()) and not self._update_active():
            self._start_update("a claimed command has no result yet")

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
        if c.get("kind") != "update":
            self.log("update: command %s of unknown kind %r ignored" % (c.get("id"), c.get("kind")))
            return
        write_atomic(self._pending(), json.dumps({"command_id": str(c["id"]), "claimed_at": _utc(now)}) + "\n")
        self._start_update("command %s" % c["id"])


def _systemctl(argv):
    import subprocess
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    return p.returncode, (p.stdout or "").strip()
