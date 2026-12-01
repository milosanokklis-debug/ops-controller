"""A file-backed ops-hub CLI for end-to-end tests: `ops-hub call METHOD PATH [JSON]` against a tests.memhub3 World
pickled at $FAKE_HUB (one device d1, lane personal). Prints "<status> ..." on stderr and the body on stdout, like the
real client. Each call appends whether CLAUDE_CODE_OAUTH_TOKEN was in its env to $FAKE_HUB.env."""
import fcntl
import itertools
import json
import os
import pickle
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from opsctl.hub import HubError  # noqa: E402
from tests.memhub3 import DeviceHub, World  # noqa: E402


def save(w, path):
    w._next, w.seq = next(w.seq), None
    with open(path + ".tmp", "wb") as f:
        pickle.dump(w, f)
    os.replace(path + ".tmp", path)
    w.seq = itertools.count(w._next)


def load(path):
    with open(path, "rb") as f:
        w = pickle.load(f)
    w.seq = itertools.count(w._next)
    return w


def route(h, method, path, body):
    body = body or {}
    p, _, q = path.partition("?")
    m = re.match(r"^/queue/([^/]+)/(\w+)$", p)
    if method == "POST" and p == "/queue/claim":
        j = h.claim_stage(body.get("stage"))
        return (200, j) if j else (204, None)
    if method == "POST" and p == "/heartbeat":
        return 200, {"ok": h.heartbeat(body.get("running_jobs"), body.get("disk_free_gb"))}
    if method == "GET" and p == "/jobs":
        args = dict(kv.split("=", 1) for kv in q.split("&") if "=" in kv)
        return 200, h.jobs(flag=args.get("flag"), state=args.get("state"))
    if method == "GET" and p == "/usage":
        return 200, h.usage_get()
    if method == "PUT" and p == "/usage":
        return 200, h.set_usage(body.get("state"), body.get("ttl_min"))
    if m and method == "POST":
        jid, verb = m.groups()
        if verb == "renew":
            return 200, h.renew(jid)
        if verb == "report":
            return 200, h.report(jid, body.get("note"), state=body.get("state"), pr_url=body.get("pr_url"))
        if verb == "complete":
            return 200, h.complete(jid, body.get("result"), body.get("pr_url"), body.get("note"))
        if verb == "ask":
            return 200, h.ask(jid, body.get("text"), body.get("audience"))
        if verb == "qualify":
            return 200, h.qualify(jid, body["handoff"], body["brief"], body["agent"], body["tier"], body["reasoning"],
                                  mode=body.get("mode"))
        if verb == "progress":
            text = body.pop("text")
            return 200, h.progress(jid, text, **body)
    m = re.match(r"^/jobs/([^/]+)/flags(?:/(\w+)/clear)?$", p)
    if m and method == "POST":
        if m.group(2):
            return 200, h.clear_flag(m.group(1), m.group(2))
        return 200, h.set_flag(m.group(1), body["kind"], body["reason"])
    m = re.match(r"^/questions/([^/]+)/answer$", p)
    if m and method == "POST":
        return 200, h.answer(m.group(1), body["answer"])
    if method == "POST" and p == "/jobs":
        return 200, h.create_job(body)
    return 404, {"error": "no_route"}


def main(argv):
    path = os.environ["FAKE_HUB"]
    with open(path + ".env", "a") as f:
        f.write("%d\n" % ("CLAUDE_CODE_OAUTH_TOKEN" in os.environ))
    if argv[:1] != ["call"]:
        return 2
    method, p = argv[1], argv[2]
    body = json.loads(argv[3]) if len(argv) > 3 else None
    with open(path + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        w = load(path)
        w.now = time.time()
        try:
            status, data = route(DeviceHub(w, "d1", "personal"), method, p, body)
        except HubError as e:
            status, data = e.status or 500, e.body
        save(w, path)
    sys.stderr.write("%d\n" % status)
    if data is not None:
        sys.stdout.write(json.dumps(data))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
