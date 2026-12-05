"""Stand-in for the ops-hub CLI (client-v0.1.0): same I/O as `ops-hub call METHOD PATH [JSON]`.

Status line "<code> <text>" on stderr, body on stdout, exit 0 on 2xx and 1 otherwise. Hub down (a file `down`
in FAKE_HUB_DIR): "ops-hub: fetch failed" on stderr, exit 1, no status line. Every call is logged to calls.jsonl.
Responses: FAKE_HUB_DIR/responses.json maps "METHOD /path" to a list of [status, body]; the first is used and
removed (the last one stays). Default: 200 {}. A third element is a Retry-After value, printed as the client does.
"""
import json
import os
import sys

d = os.environ["FAKE_HUB_DIR"]
args = sys.argv[1:]
with open(os.path.join(d, "calls.jsonl"), "a") as f:
    f.write(json.dumps(args) + "\n")
if os.path.exists(os.path.join(d, "down")):
    sys.stderr.write("ops-hub: fetch failed\n")
    sys.exit(1)
if not args or args[0] != "call":
    sys.stderr.write("ops-hub: fake handles only call\n")
    sys.exit(2)
method, path = args[1], args[2]
if len(args) > 3:
    json.loads(args[3])
rp = os.path.join(d, "responses.json")
resp = {}
if os.path.exists(rp):
    with open(rp) as f:
        resp = json.load(f)
key = "%s %s" % (method, path)
status, body, retry_after = 200, {}, None
if resp.get(key):
    status, body, retry_after = (resp[key][0] + [None])[:3]
    if len(resp[key]) > 1:
        resp[key].pop(0)
        with open(rp, "w") as f:
            json.dump(resp, f)
sys.stderr.write("%d X\n" % status)
if retry_after is not None:
    sys.stderr.write("retry-after: %s\n" % retry_after)
if body is not None and status != 204:
    sys.stdout.write(json.dumps(body))
sys.exit(0 if 200 <= status < 300 else 1)
