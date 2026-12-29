"""The hold while this device's Claude login does not work (docs/design.md "Claude login").

A run that ended on Claude Code's own login error (usage.login_hit) starts it. While `login_hold` is set nothing starts
here, stopped slots wait in state `login`, and the owner has one HELPMEE with the sign-in step. `claude auth status`,
one local child every PROBE_EVERY seconds (at most 1440 a day, only during a hold), says when the login works; then the
hold ends and the stopped runs go on. Its output names the account: only the state is taken, then its files go. A probe
running longer than PROBE_MAX is killed. A login that fails again within REPEAT_WITHIN of a hold's end only looks fine
to the probe, so the next hold's first probe waits REPEAT_WAIT, twice as long for each repeat, at most
REPEAT_WAIT_MAX."""
import os

from opsctl import config, connections, owner_path, usage
from opsctl.claude import Command
from opsctl.hub import HubError
from opsctl.listen.common import _active

ASK = ("The Claude login on %s expired. Sign in from the site's Connections page, or run `claude auth login` on that PC "
       "as this listener's user. Work continues by itself after that.")
ASK_TOKEN = (" This listener signs in with CLAUDE_CODE_OAUTH_TOKEN: renew that token with `claude setup-token` on that "
             "PC and restart the listener.")
PROBE_EVERY = 60
PROBE_MAX = 60
REPEAT_WITHIN = 1800
REPEAT_WAIT, REPEAT_WAIT_MAX = 900, 7200


class LoginMixin:
    """Methods of Listener (opsctl/listener.py); its state: login_hold, login_flag, login_released (saved), login_handle,
    login_probe and login_probe_at."""

    def _login_hit(self, jid, role, log, now):
        """True when the ended run whose log is at log stopped on the Claude login: the hold starts, or goes on."""
        if not log or not usage.login_hit(log):
            return False
        if not self.login_hold:
            last = self.login_released
            repeats = last["repeats"] + 1 if last and now - last["at"] < REPEAT_WITHIN else 0
            wait = min(REPEAT_WAIT_MAX, REPEAT_WAIT * 2 ** (repeats - 1)) if repeats else 0
            self.login_hold = {"jobs": [], "refused": [], "asked": False, "repeats": repeats,
                               "probe_at": now + wait}
            self.log("the Claude login on %s expired: nothing starts until it works again" % self.device)
        jid, jobs = str(jid), self.login_hold["jobs"]
        if jid not in jobs:
            jobs.append(jid)
            if jobs[0] != jid:
                self._login_note(jid, "%s stopped: the Claude login on %s expired; it continues by itself after the "
                                      "sign-in" % (role, self.device))
        return True

    def _login_note(self, jid, text):
        try:
            self.hub.progress(jid, text)
        except HubError as e:
            self.log("job %s: login note not posted: %s" % (jid, e))

    def _login_ask(self):
        """One HELPMEE per hold, none while that of an earlier hold is still up, on the first stopped job; on the next job
        here when that one takes no flag (a done job) or has another HELPMEE up. One with this text is ours, its reply was
        lost. Tried again each poll until the hub took it."""
        hold = self.login_hold
        if not hold or hold["asked"]:
            return
        if self.login_flag:
            job = self._fresh(self.login_flag["job"])
            if job is False:
                return
            if self._login_own(_active(job or {}, "helpmee")):
                hold["asked"] = True
                return
            self.login_flag = None
        reason = ASK % self.device + (ASK_TOKEN if self.env.get("CLAUDE_CODE_OAUTH_TOKEN") else "")
        listed = {str(j.get("id")): j for j in self.listed if isinstance(j, dict) and j.get("lane") in (None, self.lane)}
        for jid in dict.fromkeys(hold["jobs"] + list(self.slots) + list(listed)):
            if jid in hold["refused"]:
                continue
            job = listed.get(jid) or self.jobs.get(jid) or {}
            try:
                job = job if _active(job, "helpmee") else self.hub.set_flag(jid, "helpmee", reason)
            except HubError as e:
                self.log("job %s: HELPMEE for the Claude login not set: %s" % (jid, e))
                if e.status is None or e.status == 429 or e.status >= 500:
                    return
                hold["refused"].append(jid)
                continue
            up = _active(job, "helpmee")
            if up and up.get("reason") != reason:
                continue
            hold["asked"] = True
            self.login_flag = up and {"id": up.get("id"), "job": jid, "state": job.get("state")}
            self.log("job %s: HELPMEE set: the Claude login on %s expired" % (jid, self.device))
            return

    def _login_own(self, flag):
        """The flag is the last sign-in HELPMEE."""
        return bool(flag and self.login_flag and flag.get("id") == self.login_flag["id"])

    def _flag_up(self, job, kinds):
        """One of these flags is up on the job, the listener's own sign-in HELPMEE left out: it says nothing about it. An item
        kept for the board's PM counts as a HELPMEE."""
        return ("helpmee" in kinds and str(job.get("id")) in owner_path.holds(self.state_dir)) or any(f and not self._login_own(f) for f in (_active(job, k) for k in kinds))

    def _login_leftover(self, jid, job, flag):
        """The sign-in HELPMEE outlived its hold: _stale_helpmee, which tries once, clears it after the job changed state."""
        if not self.login_hold and job.get("state") != self.login_flag["state"]:
            self._stale_helpmee(jid, job, flag)

    def _login_tick(self, now):
        """Never waits: starts, reads or kills the probe. A finished site sign-in probes at once."""
        signed_in = False
        if self.login_handle is not None:
            rc = self.login_handle.poll()
            if rc is not None:
                self.login_handle, signed_in = None, rc == 0
        hold = self.login_hold
        if not hold:
            return
        if self.login_probe is not None:
            running = self.login_probe.poll() is None
            if running and not signed_in and now - self.login_probe_at < PROBE_MAX:
                return
            state = self._login_probe_end(running, now)
            if state in ("connected", "expiring"):
                self._login_release(now)
                return
        if not signed_in and now < hold["probe_at"]:
            return
        self._login_probe_clean()
        self.login_probe_at, hold["probe_at"] = now, now + PROBE_EVERY
        try:
            self.login_probe = self.launcher.launch(Command(argv=["claude", "auth", "status", "--json"], cwd=config.HERE,
                                                            stdin=""), dict(self.env))
            hold["probe_log"] = self.login_probe.out_path
        except Exception as e:  # noqa: BLE001 the next probe tries again
            self.log("claude login: probe not started: %s" % e)

    def _login_probe_end(self, running, now):
        """The login state the probe printed, None for one that is killed; its output files are removed."""
        h, self.login_probe = self.login_probe, None
        state = None
        if running:
            h.kill()
        else:
            try:
                with open(h.out_path) as f:
                    item = connections.login_item(f.read(), now)
                state, why = item["state"], item.get("last_error")
            except OSError as e:
                why = str(e)
            if state in (None, "unknown") and self.login_hold.get("probe_error") != why:
                self.login_hold["probe_error"] = why
                self.log("claude login: state unknown: %s" % why)
        self._login_probe_clean()
        return state

    def _login_probe_clean(self):
        """Remove the last probe's output, also one of a listener that stopped during it (login_hold is saved)."""
        path = self.login_hold.pop("probe_log", None)
        for p in (path, os.path.splitext(path)[0] + ".err") if path else ():
            if os.path.exists(p):
                os.remove(p)

    def _login_release(self, now):
        """The login works: the hold ends, and the HELPMEE is cleared where the hub allows it (it refuses while the job's
        state is the one it was set in: _login_leftover)."""
        self.login_released = {"at": now, "repeats": self.login_hold["repeats"]}
        self.login_hold = None
        self.log("the Claude login on %s works again: stopped runs go on" % self.device)
        jid = (self.login_flag or {}).get("job")
        job = self._fresh(jid) if jid else None
        if not job or not self._login_own(_active(job, "helpmee")):
            return
        try:
            self.hub.clear_flag(jid, "helpmee")
        except HubError as e:
            self.log("job %s: HELPMEE for the Claude login not cleared: %s" % (jid, e))

    def _resume_signed_in(self, now):
        """Slots stopped on the Claude login continue their session, by priority, then oldest first, ahead of queued and
        new work. A Builder waits for build room, as after a restart request."""
        due = [j for j, s in self.slots.items() if s.get("state") == "login" and now >= s["resume_at"]]
        for jid in self._by_priority(due, "login_at"):
            s = self.slots[jid]
            if not self._resume_held(jid, now) and self._go_on(
                    jid, s, now, "the Claude sign-in", "The Claude login works again; continue exactly where you stopped."):
                self._login_note(jid, "%s resumed after the Claude sign-in" % s["role"])
