"""CI of a hub job's PR, read with gh (the job's GitHub account). No model runs here.

gh 2.46 has neither `gh pr checks --json` nor `gh pr update-branch`, so the listener reads checks from
`gh pr view --json statusCheckRollup`, how far the PR is behind its base from the compare API, and updates a stale
branch with the REST update-branch call (GitHub's "Update branch": a merge on the server, pinned to the head sha,
never a force). Design: docs/design.md, "CI of a job's PR".
"""
import json
import re
import subprocess
import time
from urllib.parse import quote

VIEW_FIELDS = ("state,mergedAt,headRefName,headRefOid,baseRefName,isCrossRepository,isDraft,mergeable,statusCheckRollup,"
               "autoMergeRequest")
FAILED = {"FAILURE", "CANCELLED", "TIMED_OUT", "ACTION_REQUIRED", "STARTUP_FAILURE", "ERROR", "STALE"}
PASSED = {"SUCCESS", "SKIPPED", "NEUTRAL"}
TIMEOUT = 20  # gh runs inside the listener's tick: a hung call must not hold the queue long
TOKEN_TTL = 600
FILES_MAX = 3000  # GitHub lists no more changed files of a PR
FILES_WAIT_MAX = 600  # seconds: the longest wait after a failed read of that list
RULES_TTL = 600  # one read of a base branch's rules, and one of its workflow, per repo in this time
WORKFLOW = ".github/workflows/greenlight.yml"


def _checks(view):
    """[{name, url, verdict, done, run}] of the view's check list; `run` is what a newer run of it replaces."""
    out = []
    for c in view["statusCheckRollup"]:
        if not isinstance(c, dict):
            raise ValueError("bad check entry")
        if c.get("__typename") == "StatusContext" or "context" in c:
            name, url, verdict = c.get("context"), c.get("targetUrl"), c.get("state")
            done = verdict not in ("PENDING", "EXPECTED", None)
        else:
            name, url, verdict = c.get("name"), c.get("detailsUrl"), c.get("conclusion")
            done = c.get("status") == "COMPLETED"
        started = str(c.get("startedAt") or "")
        out.append({"name": str(name or "?"), "url": str(url or ""), "verdict": verdict, "done": done,
                    "run": (str(c.get("workflowName") or ""), str(name or "?")),
                    "started": "" if started.startswith("0001-") else started})
    return out


def _newest(checks):
    """The newest run of each check. One that has not started is the newest; of two equal ones the worse counts."""
    out = {}
    for c in sorted(checks, key=lambda c: (not c["done"] and not c["started"], c["started"], c["verdict"] != "SUCCESS")):
        out[c["run"]] = c
    return list(out.values())


def read(view, required=()):
    """{open, merged, merged_at, cross, draft, head, branch, base, status: green|pending|red|conflict, failing: [{name, url}],
    waits, ran, auto_merge}. Raises ValueError for anything that is not a PR view with a check list.
    required: the check names the base branch requires. Then only the newest run of a check counts, and green needs a
    SUCCESS of each: a missing, skipped or neutral one is in `waits` and reads pending. None: the names could not be
    read, so nothing is green. ran: a required check (any check when none is required) runs or ran at the head; a skipped
    one did not."""
    if not isinstance(view, dict) or not isinstance(view.get("statusCheckRollup"), list):
        raise ValueError("not a PR view with statusCheckRollup")
    checks = _checks(view)
    if required != ():
        checks = [c for c in _newest(checks) if c["verdict"] != "CANCELLED" or required is None or c["name"] in required]
    failing = [c for c in checks if c["done"] and c["verdict"] in FAILED]
    passed = {c["name"] for c in checks} - {c["name"] for c in checks if not c["done"] or c["verdict"] != "SUCCESS"}
    waits = ["the required checks, which cannot be read"] if required is None else [n for n in required if n not in passed]
    ran = any(not c["done"] or c["verdict"] not in ("SKIPPED", "NEUTRAL") for c in checks
              if not required or c["name"] in required)
    if view.get("mergeable") == "CONFLICTING":
        status = "conflict"
    elif failing:
        status = "red"
    elif waits or any(not c["done"] or c["verdict"] not in PASSED for c in checks):
        status = "pending"
    else:
        status = "green"
    merged = view.get("state") == "MERGED" or bool(view.get("mergedAt"))
    return {"open": view.get("state") == "OPEN", "merged": merged, "merged_at": str(view.get("mergedAt") or ""),
            "cross": bool(view.get("isCrossRepository")), "draft": bool(view.get("isDraft")),
            "head": str(view.get("headRefOid") or ""), "branch": str(view.get("headRefName") or ""),
            "base": str(view.get("baseRefName") or ""), "status": status,
            "failing": [{"name": c["name"], "url": c["url"]} for c in failing], "waits": waits, "ran": ran,
            "auto_merge": bool(view.get("autoMergeRequest"))}


def verdict(st):
    """The CI status of a read() in words, with the required checks that have no success yet."""
    return st["status"] + (" (no success at the head yet: %s)" % ", ".join(st["waits"])
                           if st["status"] == "pending" and st["waits"] else "")


def argv_repo(argv):
    """owner/name that a gh argv acts on: of its PR url, else of its `repos/<owner>/<name>/...` path; else None."""
    from opsctl import agents
    for a in map(str, argv):
        if agents.PR_URL.fullmatch(a):
            return agents.pr_repo(a)
        if a.startswith("repos/"):
            return "/".join(a.split("/")[1:3])
    return None


def rules_argv(repo, base):
    return ["api", "repos/%s/rules/branches/%s?per_page=100" % (repo, quote(base, safe=""))]


def workflow_argv(repo, base):
    return ["api", "repos/%s/contents/%s?ref=%s" % (repo, WORKFLOW, quote(base, safe="")),
            "-H", "Accept: application/vnd.github.raw"]


def files_argv(pr):
    from opsctl import agents
    return ["api", "repos/%s/pulls/%s/files?per_page=100" % (agents.pr_repo(pr), pr.rsplit("/", 1)[1]),
            "--paginate", "--jq", ".[] | [.filename, .previous_filename] | @json"]


class Reads:
    """gh (argv -> (rc, output)) with PR reads that know the base branch's required checks. rules: {(repo, base):
    (read again at, names, wait), (repo, base, WORKFLOW): (read again at, waits for ready, wait), pr: (head, its changed
    files or None, when they may be read again, the wait)}, shared by a caller that lives longer than one read. now: that
    caller's clock."""

    def __init__(self, gh, rules=None, now=None):
        self.gh, self.rules, self.now = gh, {} if rules is None else rules, now

    def _time(self):
        return time.time() if self.now is None else self.now

    def __call__(self, argv):
        return self.gh(argv)

    def _cached(self, key, read):
        """read(), at most once in RULES_TTL. After a failed one (None) the wait doubles from 1 minute to RULES_TTL: at most
        148 reads a day per key while gh keeps failing."""
        due, said, wait = self.rules.get(key) or (0, None, 0)
        if self._time() < due:
            return said
        said = read()
        wait = 0 if said is not None else min(wait * 2 or 60, RULES_TTL)
        self.rules[key] = (self._time() + (wait or RULES_TTL), said, wait)
        return said

    def required(self, repo, base):
        """The check names the rulesets of repo require on base, () for none, None when they cannot be read."""
        return self._cached((repo, base), lambda: self._read_required(repo, base))

    def _read_required(self, repo, base):
        rc, out = self.gh(rules_argv(repo, base))
        try:
            rules = json.loads(out) if rc == 0 else None
            if not isinstance(rules, list):
                return None
            return tuple(sorted({c["context"] for r in rules if r["type"] == "required_status_checks"
                                 for c in r["parameters"]["required_status_checks"]}))
        except (ValueError, TypeError, KeyError):
            return None

    def waits_for_ready(self, repo, base):
        """Whether CI of repo runs only once a PR is ready: greenlight.yml on base names `ready_for_review` outside a
        comment. None when it cannot be read."""
        return self._cached((repo, base, WORKFLOW), lambda: self._read_waits_for_ready(repo, base))

    def _read_waits_for_ready(self, repo, base):
        rc, out = self.gh(workflow_argv(repo, base))
        if rc != 0 and "HTTP 404" not in str(out):
            return None
        return rc == 0 and bool(re.search(r"\bready_for_review\b", re.sub(r"#.*", "", out)))

    def files(self, pr, head):
        """Every path the PR changes, the old name of a moved file too, or None when the full list cannot be read. Read
        once per head, also when GitHub cut the list off (a new read of that head is cut off too). After a failed read the
        wait doubles from 1 to 10 minutes: at most 148 reads a day per PR while gh keeps failing."""
        seen, paths, due, wait = self.rules.get(pr) or (None, None, 0, 0)
        if seen != head:
            due, wait = 0, 0
        elif paths is not None or self._time() < due:
            return paths
        paths, cut = self._read_files(pr)
        wait = min(wait * 2 or 60, FILES_WAIT_MAX)
        self.rules[pr] = (head, paths, float("inf") if cut else self._time() + wait, wait)
        return paths

    def _read_files(self, pr):
        """(the paths, None when they are not known; whether GitHub cut the list off)."""
        rc, out = self.gh(files_argv(pr))
        try:
            rows = [json.loads(line) for line in out.splitlines() if line.strip()] if rc == 0 else None
            if rows is None or len(rows) >= FILES_MAX:
                return None, rows is not None
            paths = [name for new, old in rows for name in (new, old) if name]
        except (ValueError, TypeError):
            return None, False
        return (paths if all(isinstance(name, str) for name in paths) else None), False

    def pr(self, pr):
        """read() of the PR; ValueError says why it cannot be read. Without required checks a PR on which nothing ran is
        green only in a repo that tests drafts."""
        from opsctl import agents
        rc, out = self.gh(view_argv(pr))
        if rc != 0:
            raise ValueError("gh rc %s: %s" % (rc, out))
        view, repo = json.loads(out), agents.pr_repo(pr)
        base = read(view)["base"]
        st = read(view, self.required(repo, base))
        if st["status"] == "green" and not st["ran"] and self.waits_for_ready(repo, base) is not False:
            st.update(status="pending", waits=["a CI run"])
        return st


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
