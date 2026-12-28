"""One pull request per repo for a job of an AI-managed project: `opsctl job pr-open` is how its Builder opens one, and
review, qa-request and done refuse a second one made some other way. Devops' `opsctl job fix-pr` PRs are not recorded as
the job's, so they never count. Classic jobs are not limited."""
from opsctl import agents, ci
from opsctl.proof import Refused


def managed(env):
    """The listener names the board only for an agent on a job of an AI-managed project."""
    from opsctl.managed import BOARD_ENV  # here: opsctl.managed imports jobcli, which imports this module
    return bool(env.get(BOARD_ENV))


def _branch_states(gh, repo, branch):
    """{url: OPEN, MERGED or CLOSED} of the PRs GitHub shows on the job's branch."""
    rc, text = gh(ci.list_argv(repo, branch))
    try:
        return {url: row[0] for url, row in ci.read_list(text if rc == 0 else "", branch, [repo]).items()}
    except ValueError:
        raise Refused("cannot list the PRs of %s with gh (rc %s), so no PR was opened: try again" % (repo, rc))


def open_pr(job, repos, args, env):
    """Open the job's PR on args.repo from the job's branch and return its url; Refused when the repo has one already."""
    if not managed(env):
        raise Refused("pr-open is for jobs of an AI-managed project; here use `gh pr create`")
    repo, branch = args.repo.lower(), job.get("branch") or "ops/%s" % job["id"]
    if repo not in repos:
        raise Refused("%s is not one of the job's repos (%s)" % (args.repo, ", ".join(repos)))
    listed, dropped = _branch_states(args.gh, repo, branch), agents.dropped_prs(job)
    recorded = [pr for pr in agents.job_prs(job, repos) if agents.pr_repo(pr) == repo]
    for pr in dict.fromkeys(recorded + list(listed)):
        if pr not in dropped or listed.get(pr, "CLOSED") != "CLOSED":
            raise Refused("one pull request per repo: %s already has %s for this job. Push later fixes to its branch %s. "
                          "Closed without a merge: `opsctl job pr-drop --pr <url> --reason <why>`, then try again. Merged: ask "
                          "the PM with `opsctl job ask`" % (repo, pr, branch))
    rc, said = args.gh(["pr", "create", "-R", repo, "--head", branch, "--title", args.title, "--body-file", args.body_file]
                       + ["--draft"] * args.draft)
    url = (said.split() or [""])[-1]
    if rc != 0 or not agents.PR_URL.fullmatch(url):
        raise Refused("the PR was not opened (is %s pushed?): %s" % (branch, agents._one(said)))
    return url


def check_one_per_repo(job, prs, repos, state):
    """Refused when prs (named on the command line) and the job's recorded PRs hold two for one repo. A dropped PR does
    not count while GitHub shows it closed. state: pr -> OPEN, MERGED, CLOSED or None."""
    dropped, by_repo = agents.dropped_prs(job), {}
    for pr in dict.fromkeys(agents.job_prs(job, repos) + prs):
        by_repo.setdefault(agents.pr_repo(pr), []).append(pr)
    for repo, found in by_repo.items():
        if len(found) > 1:
            found = [pr for pr in found if pr not in dropped or state(pr) != "CLOSED"]
        if len(found) > 1:
            raise Refused("one pull request per repo, and %s has %s for this job. Keep one with the whole change, close "
                          "each other one (`gh pr close`), run `opsctl job pr-drop --pr <url> --reason <why>` for it and try "
                          "again. If two are merged already, ask the PM with `opsctl job ask`" % (repo, " and ".join(found)))
