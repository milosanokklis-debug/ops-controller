"""CI of a hub job's PR, read with gh (the job's GitHub account). No model runs here.

gh 2.46 has neither `gh pr checks --json` nor `gh pr update-branch`, so the listener reads checks from
`gh pr view --json statusCheckRollup`, how far the PR is behind its base from the compare API, and updates a stale
branch with the REST update-branch call (GitHub's "Update branch": a merge on the server, pinned to the head sha,
never a force). Design: docs/design.md, "CI of a job's PR".
"""
import json
import subprocess
import time

VIEW_FIELDS = ("state,mergedAt,headRefName,headRefOid,baseRefName,isCrossRepository,isDraft,mergeable,statusCheckRollup,"
               "autoMergeRequest")
FAILED = {"FAILURE", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE", "ERROR", "STALE"}
PASSED = {"SUCCESS", "SKIPPED", "NEUTRAL"}
TIMEOUT = 20  # gh runs inside the listener's tick: a hung call must not hold the queue long
TOKEN_TTL = 600


def read(view):
    """{open, merged, merged_at, cross, draft, head, branch, base, status: green|pending|red|conflict, failing: [{name, url}],
    auto_merge}. Raises ValueError for anything that is not a PR view with a check list."""
    if not isinstance(view, dict) or not isinstance(view.get("statusCheckRollup"), list):
        raise ValueError("not a PR view with statusCheckRollup")
    failing, pending = [], False
    for c in view["statusCheckRollup"]:
        if not isinstance(c, dict):
            raise ValueError("bad check entry")
        if c.get("__typename") == "StatusContext" or "context" in c:
            name, url, verdict = c.get("context"), c.get("targetUrl"), c.get("state")
            done = verdict not in ("PENDING", "EXPECTED", None)
        else:
            name, url, verdict = c.get("name"), c.get("detailsUrl"), c.get("conclusion")
            done = c.get("status") == "COMPLETED"
        if done and verdict in FAILED:
            failing.append({"name": str(name or "?"), "url": str(url or "")})
        elif not done or verdict not in PASSED:
            pending = True
    if view.get("mergeable") == "CONFLICTING":
        status = "conflict"
    elif failing:
        status = "red"
    elif pending:
        status = "pending"
    else:
        status = "green"
    merged = view.get("state") == "MERGED" or bool(view.get("mergedAt"))
    return {"open": view.get("state") == "OPEN", "merged": merged, "merged_at": str(view.get("mergedAt") or ""),
            "cross": bool(view.get("isCrossRepository")), "draft": bool(view.get("isDraft")),
            "head": str(view.get("headRefOid") or ""), "branch": str(view.get("headRefName") or ""),
            "base": str(view.get("baseRefName") or ""), "status": status, "failing": failing,
            "auto_merge": bool(view.get("autoMergeRequest"))}


def view_argv(pr):
    return ["pr", "view", pr, "--json", VIEW_FIELDS]


def list_argv(repo, branch):
    return ["pr", "list", "-R", repo, "--head", branch, "--state", "all", "--json",
            "url,state,headRefName,headRefOid,isCrossRepository,mergedAt"]


def read_list(text, branch, repos):
    """{url: (state, merged_at, head sha)} of a `list_argv` answer's PRs from branch itself (no fork) on one of repos.
    Raises ValueError for anything that is not a list."""
    from opsctl import agents
    rows = json.loads(text)
    if not isinstance(rows, list):
        raise ValueError("not a list of PRs")
    return {r["url"]: (r.get("state"), r.get("mergedAt"), str(r.get("headRefOid") or "")) for r in rows
            if isinstance(r, dict) and isinstance(r.get("url"), str) and agents.PR_URL.fullmatch(r["url"])
            and agents.pr_repo(r["url"]) in repos and r.get("headRefName") == branch and r.get("isCrossRepository") is False}


def behind_argv(repo, base, head):
    return ["api", "repos/%s/compare/%s...%s" % (repo, base, head), "--jq", ".behind_by"]


def update_argv(repo, number, head):
    return ["api", "-X", "PUT", "repos/%s/pulls/%s/update-branch" % (repo, number), "-f", "expected_head_sha=%s" % head]


def without_tokens(env):
    """env without the listener's own tokens, for a child that gets one repo's account."""
    return {k: v for k, v in env.items() if k not in ("GH_TOKEN", "GITHUB_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")}


class Gh:
    """gh for the listener: gh(repo, argv) -> (rc, stdout; on failure one line of stderr), with the GitHub account the settings map for repo.
    The token is looked up once per repo and kept in memory for TOKEN_TTL seconds; it never reaches argv or a log."""

    def __init__(self, github, env, run=subprocess.run):
        self.github, self.env, self.run = github, dict(env), run
        self.cache = {}  # repo -> (expires, env overlay)

    def env_for(self, repo):
        """The GitHub account env overlay for repo, from the TOKEN_TTL cache."""
        now = time.time()
        hit = self.cache.get(repo)
        if hit and hit[0] > now:
            return hit[1]
        overlay = dict(self.github.env_for(repo, self.env)[1])  # AccountError: no fallback to another account
        self.cache[repo] = (now + TOKEN_TTL, overlay)
        return overlay

    def __call__(self, repo, argv):
        try:
            env = without_tokens(self.env)
            env.update(self.env_for(repo))
            p = self.run(["gh"] + list(argv), env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                         timeout=TIMEOUT)
        except Exception as e:  # account trouble, gh missing, a timeout: the caller logs it and tries next poll
            return 1, " ".join(str(e).split())[:200]
        if p.returncode == 0:
            return 0, p.stdout or ""
        return p.returncode, " ".join((p.stderr or p.stdout or "").split())[:300]
