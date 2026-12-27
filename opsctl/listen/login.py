"""The hold while this device's Claude login does not work (docs/design.md "Claude login").

A run that ended on Claude Code's own login error (usage.login_hit) starts it. While `login_hold` is set nothing starts
here, stopped slots wait in state `login`, and the owner has one HELPMEE with the sign-in step."""
from opsctl import usage
from opsctl.hub import HubError
from opsctl.listen.common import _active

ASK = ("The Claude login on %s expired. Sign in from the site's Connections page, or run `claude auth login` on that PC "
       "as this listener's user. Work continues by itself after that.")
ASK_TOKEN = (" This listener signs in with CLAUDE_CODE_OAUTH_TOKEN: renew that token with `claude setup-token` on that "
             "PC and restart the listener.")


class LoginMixin:
    """Methods of Listener (opsctl/listener.py); its state: login_hold (saved)."""

    def _login_hit(self, jid, role, log, now):
        """True when the ended run whose log is at log stopped on the Claude login: the hold starts, or goes on."""
        if not log or not usage.login_hit(log):
            return False
        if not self.login_hold:
            self.login_hold = {"at": now, "jobs": [], "refused": [], "asked": False}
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
        """One HELPMEE per hold, on the first stopped job; on the next job here when that one takes no flag (a done job)
        or has another HELPMEE up. Tried again each poll until the hub took it."""
        hold = self.login_hold
        if not hold or hold["asked"]:
            return
        reason = ASK % self.device + (ASK_TOKEN if self.env.get("CLAUDE_CODE_OAUTH_TOKEN") else "")
        listed = {str(j.get("id")): j for j in self.listed if isinstance(j, dict) and j.get("lane") in (None, self.lane)}
        for jid in dict.fromkeys(hold["jobs"] + list(self.slots) + list(listed)):
            if jid in hold["refused"] or _active(listed.get(jid) or self.jobs.get(jid) or {}, "helpmee"):
                continue
            try:
                job = self.hub.set_flag(jid, "helpmee", reason)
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
            self.log("job %s: HELPMEE set: the Claude login on %s expired" % (jid, self.device))
            return
