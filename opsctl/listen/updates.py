"""Hub "update" commands and the opsctl-update.service unit (docs/update.md)."""
import json
import os

from opsctl.listen.common import CMD_BACKOFF, RUNNING, UPDATE_UNIT, _utc


class UpdatesMixin:
    """Methods of Listener (opsctl/listener.py); no __init__, no state of its own."""

    def _update_active(self):
        return self.systemctl(["systemctl", "--user", "is-active", UPDATE_UNIT])[1] in RUNNING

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
        if c.get("kind") != "update":
            self.log("update: command %s of unknown kind %r ignored" % (c.get("id"), c.get("kind")))
            return
        from opsctl.settings import write_atomic
        write_atomic(self._pending(), json.dumps({"command_id": str(c["id"]), "claimed_at": _utc(now)}) + "\n")
        self._start_update("command %s" % c["id"])


def _systemctl(argv):
    import subprocess
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    return p.returncode, (p.stdout or "").strip()
