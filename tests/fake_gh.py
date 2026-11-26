"""A stand-in `gh` for the account tests. State lives in $FAKE_GH_DIR:
tokens.json {login: token} (the logged-in accounts), pr_author (login), calls.jsonl (argv and whether GH_TOKEN was set).
"""
import json
import os
import sys

d = os.environ["FAKE_GH_DIR"]
args = sys.argv[1:]
with open(os.path.join(d, "calls.jsonl"), "a") as f:
    f.write(json.dumps({"argv": args, "gh_token": os.environ.get("GH_TOKEN")}) + "\n")
try:
    with open(os.path.join(d, "tokens.json")) as f:
        tokens = json.load(f)
except OSError:
    tokens = {}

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
if args[:2] == ["pr", "view"]:
    with open(os.path.join(d, "pr_author")) as f:
        print(f.read().strip())
    sys.exit(0)
sys.stderr.write("fake gh: unexpected %r\n" % args)
sys.exit(2)
