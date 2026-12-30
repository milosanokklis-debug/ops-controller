"""`opsctl concierge ...`: what the Concierge may do in each lane (hub contract v3.92 /concierge/lanes/* routes).

They work only inside a live concierge turn: the listener puts the turn token in the console's env as
OPS_CONSOLE_TOKEN. Every command names its lane with --lane; the hub refuses a job of another lane (403 wrong_lane) and
logs each write as concierge.action. Prints the hub's JSON reply.
`relay --wait` waits for the lane console's reply and prints it in a data block. `route` splits a request into parts,
each with its lane, or null when the Concierge must ask. `report` prints the status report the hub wrote for each lane.
Exit 0 done, 1 hub refusal or hub unreachable, 2 refused here (bad usage or no token; nothing was sent).
"""
import json
import os
import re
import sys
import time

from opsctl import console_cli, footprint
from opsctl.agents import data_block
from opsctl.hub import HubError, Unreachable
from opsctl.jobcli import Refused, _Parser
from opsctl.settings import LANES

POLL_S = 5
WAIT_S = 590  # Claude Code ends a Bash call at 10 minutes (BASH_MAX_TIMEOUT_MS)

_LANE = r"(personal|work|hub)"
_NOT_NAMED = r"(?!-|\w|\s+(?:mode|use)\b)"
_EXPLICIT = re.compile(r"\b(?:in|on|ask|tell)\s+(?:%s|the\s+(hub)|(?:the|my)\s+%s(?!\s+\w))%s"
                       r"|\b(?:at|for|to)\s+(?:the\s+|my\s+)?(personal|hub)%s"
                       r"|\b%s\s+(?:lane|console)\b|^\s*%s\s*:" % (_LANE, _LANE, _NOT_NAMED, _NOT_NAMED, _LANE, _LANE), re.I)
_LISTED = re.compile(r"\b%s(?:\s*,|\s+or)\s*%s(?=\s*,|\W*$)" % (_LANE, _LANE), re.I)
_STARTS_WITH_LANE = re.compile(r"^\s*(?:the\s+)?%s\b(\W*$)?" % _LANE, re.I)
_ENDS_WITH_LANE = re.compile(r"\b%s(?:\s+(?:lane|console))?\W*$" % _LANE, re.I)
_PERSONAL = re.compile(r"\b(canvas|emails?|courses?|homework|scholarships?)\b", re.I)
_JOB = re.compile(r"\b(?=[\w-]*\d)[0-9a-f]{8}(?:-[0-9a-f-]{1,27})?\b", re.I)
_JOIN = re.compile(r"(?:\s*[;,.!?]*\s+(?:and\s+then|and\s+also|and|then)\b|\s*[;,.!?]+\s+also\b|\s*;|(?<=[.!?])\s|\n)[\s,]*(?:also\s+)?", re.I)


def parser():
    p = _Parser(prog="opsctl concierge", description="the Concierge's commands in every lane (only inside its turn)")
    sub = p.add_subparsers(dest="cmd", parser_class=_Parser)

    def command(name, text):
        c = sub.add_parser(name, help=text)
        c.add_argument("--lane", choices=LANES, required=True)
        return c

    j = command("jobs", "the lane's jobs (as GET /jobs)")
    for k in ("flag", "state", "fields", "limit", "cursor"):
        j.add_argument("--" + k)
    command("job", "one job: state, handoff, questions, flags, progress").add_argument("id")
    c = command("create", "a v3 draft job in the lane (then submit it)")
    c.set_defaults(json=None, drive=None)
    c.add_argument("--repo", help="owner/name; leave it out and the Qualifier picks the repos")
    c.add_argument("--title", required=True)
    c.add_argument("--prompt", required=True)
    c.add_argument("--related", action="append", help="a related repo (repeatable)")
    c.add_argument("--path", default=".", help="where in the repo the work happens (default .)")
    for name, text in (("submit", "draft -> qualifying"), ("retry", "retry a job")):
        c = command(name, text)
        c.set_defaults(note=None)
        c.add_argument("id")
    for name in ("approve", "reject", "cancel"):
        c = command(name, "%s a job" % name)
        c.add_argument("id")
        c.add_argument("--note", required=name == "reject")
    c = command("answer", "answer an open question of a job (- reads the answer from stdin)")
    for k in ("id", "question", "text"):
        c.add_argument(k)
    c = command("relay", "a message to the lane's console")
    c.add_argument("--text", required=True)
    c.add_argument("--wait", action="store_true", help="wait for the reply, up to 10 minutes")
    c = sub.add_parser("report", help="the status report of every lane, written by the hub (hub v3.121)")
    c.add_argument("--lane", choices=LANES, help="this lane only")
    console_cli.add_report(c)
    sub.add_parser("route", help="split a request into parts with their lane").add_argument("--text", required=True)
    return p


def _ok(turn, method, path, body=None):
    status, data = turn.call(method, path, body)
    if not 200 <= status < 300:
        d = data if isinstance(data, dict) else {"detail": data}
        raise HubError("%s %s: %d %s: %s" % (method, path, status, d.get("error"), d.get("detail")), status, data)
    return data


def relay(turn, lane, text, wait, sleep, clock):
    """The posted message; with wait, {replied, state, messages} once the lane console is idle again or time is up."""
    at = "/concierge/lanes/%s/console" % lane
    sent = _ok(turn, "POST", at + "/messages", {"text": text})
    if not wait:
        return sent
    end, last, state, replied = clock() + WAIT_S, sent["seq"], None, False
    while True:
        try:
            v = _ok(turn, "GET", "%s?after=%d" % (at, last))
            last, state = v["last_seq"], v["state"]
            replied = state in ("idle", "error") and not v["pending"]["owner"]
        except Unreachable:
            pass  # one lost poll; the next one asks again
        if replied or clock() + POLL_S > end:
            break
        sleep(POLL_S)
    v = _ok(turn, "GET", "%s?after=%d" % (at, sent["seq"]))
    return {"lane": lane, "replied": replied, "state": state, "messages": [m["body"].get("text") for m in v["messages"]]}


def report(turn, lanes):
    """(text, every lane was read): one lane that cannot be read is named and does not hide the others."""
    parts, ok = [], True
    for lane in lanes:
        try:
            parts.append(_ok(turn, "GET", "/concierge/lanes/%s/report" % lane)["text"])
        except HubError as e:
            ok = False
            parts.append("The %s lane could not be read: %s" % (lane, e))
    return "\n\n".join(parts), ok


def _names(repo):
    """A repo name as it is typed or spoken: ops-hub, ops hub."""
    return re.compile(r"(?<![\w-])%s(?![\w-])" % re.escape(repo.split("/")[-1]).replace(r"\-", "[- ]"), re.I)


_HUB_REPOS = [(r, _names(r)) for r in footprint.HUB_REPOS]


class _Board:
    """The open jobs of each lane, read once, and only when a part needs them."""

    def __init__(self, turn):
        self.turn, self._jobs = turn, None

    def jobs(self):
        if self._jobs is None:
            self._jobs = [dict(j, lane=lane) for lane in LANES
                          for j in _ok(self.turn, "GET", "/concierge/lanes/%s/jobs?open=1&fields=summary" % lane)]
        return self._jobs

    def lane_of_job(self, ref):
        for j in self.jobs():
            if j["id"].lower().startswith(ref.lower()):
                return j["lane"]
        for lane in LANES if len(ref) == 36 else ():  # a closed job, by its full id
            if self.turn.call("GET", "/concierge/lanes/%s/jobs/%s" % (lane, ref))[0] == 200:
                return lane
        return None

    def repo_lanes(self, text):
        """(repo, the lanes with an open job on it) of the first repo the text names, or None."""
        repo = next((j["repo"] for j in self.jobs() if j.get("repo") and _names(j["repo"]).search(text)), None)
        return repo and (repo, sorted({j["lane"] for j in self.jobs() if j.get("repo") == repo}))


def _cue(text, before, board):
    """(lane or None, why) of the first lane cue in the text, or None when it has none.

    A bare lane name counts alone or right after another lane ("in work and hub"), so "build and work" names none."""
    plain = text
    for _, name in _HUB_REPOS:
        plain = name.sub(" ", plain)
    lanes = {g.lower() for cue in (_EXPLICIT, _LISTED) for m in cue.finditer(plain) for g in m.groups() if g}
    first = _STARTS_WITH_LANE.search(plain)
    if first and not lanes and (_ENDS_WITH_LANE.search(before) or not before and first.group(2) is not None):
        if first.group(2) is None:
            return None, "it may name the %s lane" % first.group(1).lower()
        lanes = {first.group(1).lower()}
    if len(lanes) > 1:
        return None, "the request names the lanes %s" % " and ".join(sorted(lanes))
    if lanes:
        lane = lanes.pop()
        return lane, "the request names the %s lane" % lane
    m = _JOB.search(text)
    if m:
        lane = board.lane_of_job(m.group())
        return lane, ("job %s is in the %s lane" if lane else "job %s was not found in any lane%.0s") % (m.group(), lane)
    for repo, name in _HUB_REPOS:
        if name.search(text):
            return "hub", "%s is a hub repo" % repo
    found = board.repo_lanes(text)
    if found:
        repo, lanes = found
        return lanes[0] if len(lanes) == 1 else None, "%s has open jobs in %s" % (repo, " and ".join(lanes))
    m = _PERSONAL.search(text)
    return ("personal", "%s is a personal topic" % m.group().lower()) if m else None


def route_request(text, turn):
    """[{lane, text, why}]: a new part starts at a joiner or sentence end whose text names another lane."""
    board, parts = _Board(turn), []
    joins = [m.span() for m in _JOIN.finditer(text)]
    before = ""
    for a, b in zip([0] + [e for _, e in joins], [s for s, _ in joins] + [len(text)]):
        if not text[a:b].strip():
            continue
        cue, before = _cue(text[a:b], before, board), text[a:b]
        if parts and (cue is None or cue[0] == parts[-1]["lane"]):
            parts[-1]["end"] = b
            continue
        lane, why = cue or (None, "nothing in it names a lane")
        parts.append({"lane": lane, "why": why, "start": a, "end": b})
    return [{"lane": p["lane"], "text": text[p["start"]:p["end"]].strip(), "why": p["why"]} for p in parts]


def main(argv, env=None, out=None, hub=None, stdin=None, sleep=time.sleep, clock=time.monotonic):
    env = dict(os.environ if env is None else env)
    out, stdin, hub = out or sys.stdout, stdin or sys.stdin, hub or console_cli._hub
    try:
        a = parser().parse_args(argv)
        if not a.cmd:
            raise Refused("a command is needed (opsctl concierge --help)")
        if a.cmd == "report":
            if a.at and a.lane:
                raise Refused("--at is for the Concierge's own daily report of all lanes; leave --lane out")
        elif a.cmd not in ("relay", "route"):
            method, path, body = console_cli.route(a, stdin, a.lane)
            path = path.replace("/console/", "/concierge/lanes/%s/" % a.lane, 1)
        elif not a.text.strip():
            raise Refused("--text is empty")
        token = env.pop(console_cli.TOKEN_ENV, None)  # the hub CLI never sees it
        if not token:
            raise Refused("no %s: these commands work only inside a concierge turn" % console_cli.TOKEN_ENV)
    except Refused as e:
        out.write("opsctl concierge: %s\n" % e)
        return 2
    turn = hub(env).turn(token)
    try:
        if a.cmd == "route":
            data = route_request(a.text, turn)
        elif a.cmd == "relay":
            data = relay(turn, a.lane, a.text, a.wait, sleep, clock)
        elif a.cmd == "report" and a.at:
            data = _ok(turn, "POST", "/concierge/report-time", console_cli.report_time(a.at))
        elif a.cmd == "report":
            text, ok = report(turn, [a.lane] if a.lane else LANES)
            out.write(text + "\n")
            return 0 if ok else 1
        else:
            data = _ok(turn, method, path, body)
    except HubError as e:
        out.write("opsctl concierge: %s\n" % e)
        return 1
    text = json.dumps(data, indent=2, ensure_ascii=False)
    out.write((data_block("%s console" % a.lane, text) if a.cmd == "relay" and a.wait else text) + "\n")
    return 0
