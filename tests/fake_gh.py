"""A stand-in `gh` for the account and sweep tests. State lives in $FAKE_GH_DIR:
tokens.json {login: token} (the logged-in accounts), calls.jsonl (argv and whether GH_TOKEN was set),
api.json {path: body} (`gh api <path>?per_page=&page=` gets that page of the body's lists; `gh api -X DELETE|POST`
succeeds), prs.json {"owner/repo:branch": [pr, ...]} (`gh pr list -R owner/repo --head branch`),
repos.json {"owner/name": {repo fields, "sha": main's commit} or {"error": stderr}} (a GitHub that keeps repos: only what
is listed exists, `POST user/repos` adds to it and a branch rename changes default_branch; the key "POST" holds fields
that override the created repo, or an error).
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



def fail(text):
    sys.stderr.write(text + "\n")
    sys.exit(1)


def with_repos(path):
    """Answer a repo call from repos.json and store what it changed."""
    with open(path) as f:
        repos = json.load(f)
    flags = [args[i + 1] for i, a in enumerate(args) if a in ("-f", "-F")]
    fields = dict(f.split("=", 1) for f in flags)
    if args[1:4] == ["-X", "POST", "user/repos"]:
        over = repos.get("POST", {})
        if over.get("error"):
            fail(over["error"])
        with open(os.path.join(d, "tokens.json")) as f:
            owner = next(u for u, t in json.load(f).items() if t == os.environ.get("GH_TOKEN"))
        name = "%s/%s" % (owner, fields["name"])
        body = {"full_name": name, "private": fields.get("private") == "true", "default_branch": "main",
                "description": fields.get("description"), "html_url": "https://github.com/" + name,
                "sha": "a" * 40 if fields.get("auto_init") == "true" else None}
        body.update(over)
        repos[name.lower()] = body
    else:
        api = args[3] if args[1:3] == ["-X", "POST"] else args[1]
        parts = api.split("/")
        body = repos.get("/".join(parts[1:3]).lower())
        if body is None:
            fail("gh: Not Found (HTTP 404)")
        if body.get("error"):
            fail(body["error"])
        if parts[3:4] == ["commits"]:
            if parts[4] != body["default_branch"] or not body["sha"]:
                fail("gh: Git Repository is empty. (HTTP 409)")
            body = {"sha": body["sha"]}
        elif parts[3:4] == ["branches"] and parts[5:] == ["rename"] and parts[4] == body["default_branch"]:
            body["default_branch"] = fields["new_name"]
        elif parts[3:]:
            fail("fake gh: unexpected %r" % args)
    with open(path, "w") as f:
        json.dump(repos, f)
    print(json.dumps(body))
    sys.exit(0)


if args[:1] == ["api"] and args[1:2] != ["user"] and os.path.exists(os.path.join(d, "repos.json")):
    with_repos(os.path.join(d, "repos.json"))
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
