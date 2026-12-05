"""A stand-in `gh` for the account and sweep tests. State lives in $FAKE_GH_DIR:
tokens.json {login: token} (the logged-in accounts), calls.jsonl (argv and whether GH_TOKEN was set),
api.json {path: body} (`gh api <path>?per_page=&page=` gets that page of the body's lists; `gh api -X DELETE|POST`
succeeds), prs.json {"owner/repo:branch": [pr, ...]} (`gh pr list -R owner/repo --head branch`).
"""
import json
import os
import sys
from urllib.parse import parse_qs

d = os.environ["FAKE_GH_DIR"]
args = sys.argv[1:]
with open(os.path.join(d, "calls.jsonl"), "a") as f:
    f.write(json.dumps({"argv": args, "gh_token": os.environ.get("GH_TOKEN")}) + "\n")
try:
    with open(os.path.join(d, "tokens.json")) as f:
        tokens = json.load(f)
except OSError:
    tokens = {}

if args[:3] in (["api", "-X", "DELETE"], ["api", "-X", "POST"]):
    sys.exit(0)
if args[:1] == ["api"] and len(args) > 1 and os.path.exists(os.path.join(d, "api.json")):
    path, _, query = args[1].partition("?")
    with open(os.path.join(d, "api.json")) as f:
        data = json.load(f)
    if path in data:
        q = parse_qs(query)
        page, per = int(q.get("page", ["1"])[0]), int(q.get("per_page", ["30"])[0])
        cut = lambda v: v[(page - 1) * per:page * per] if isinstance(v, list) else v
        body = data[path]
        print(json.dumps(cut(body) if isinstance(body, list) else {k: cut(v) for k, v in body.items()}))
        sys.exit(0)
if args[:2] == ["pr", "list"]:
    try:
        with open(os.path.join(d, "prs.json")) as f:
            prs = json.load(f)
    except OSError:
        prs = {}
    print(json.dumps(prs.get("%s:%s" % (args[args.index("-R") + 1], args[args.index("--head") + 1]), [])))
    sys.exit(0)
if args[:2] == ["auth", "token"]:
    user = args[args.index("--user") + 1] if "--user" in args else None
    if os.environ.get("GH_TOKEN"):
        print(os.environ["GH_TOKEN"])  # like gh: an env token wins over the keyring
        sys.exit(0)
    if user in tokens:
        print(tokens[user])
        sys.exit(0)
    sys.stderr.write("no oauth token found for github.com account %s\n" % user)
    sys.exit(1)
if args[:2] == ["api", "user"]:
    who = [u for u, t in tokens.items() if t == os.environ.get("GH_TOKEN")]
    override = os.path.join(d, "api_user")
    if os.path.exists(override):
        with open(override) as f:
            who = [f.read().strip()]
    if not who:
        sys.stderr.write("HTTP 401: Bad credentials\n")
        sys.exit(1)
    print(who[0])
    sys.exit(0)
if args[:2] == ["api"] + [a for a in args[1:2] if a.startswith("repos/")]:
    print(args[1][len("repos/"):])
    sys.exit(0)
sys.stderr.write("fake gh: unexpected %r\n" % args)
sys.exit(2)
