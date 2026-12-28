"""What code finds out about a finished job before the Taskmaster (a model) tests it: is every PR merged or closed, is
each merged commit in the version that runs, and what `opsctl status` and `opsctl connections` report as broken.

The version that runs is the updater's installed.json stamp (docs/update.md): the controller and agents checkouts, the
website container and the deployed hub worker. A repo without a stamp on this device counts as live once merged.
"""
import json
import os
import subprocess

from opsctl import agents, claude, config, instance, status
from opsctl.hub import seconds
from opsctl.updater import CONTAINER, PLANNER, _read_json, classify, hub_checkouts, installed_file

WAIT_MAX = 24 * 3600  # then the Taskmaster runs with what is still open as a fact
GH_FILES = 100  # `gh pr view --json files` lists the first 100 files: https://github.com/cli/cli/issues/5368
CMD_TIMEOUT = 30


def connections_file(state_dir):
    """The items of the last hourly `opsctl connections --report`: probing them takes tens of seconds."""
    return os.path.join(state_dir, "connections.json")


def _cmd(run, argv, env):
    try:
        p = run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=CMD_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)
    return p.returncode, (p.stdout or "").strip()


def _pr(gh, url):
    rc, out = gh(agents.pr_repo(url), ["pr", "view", url, "--json", "state,mergeCommit,mergedAt,files"])
    if rc != 0:
        return {"url": url, "state": "unknown", "why": out, "sha": None, "docs_only": False}
    d = json.loads(out)
    paths = [f["path"] for f in d.get("files") or []]
    return {"url": url, "state": d["state"].lower(), "sha": (d.get("mergeCommit") or {}).get("oid"),
            "merged_at": d.get("mergedAt") or "",
            "docs_only": 0 < len(paths) < GH_FILES and not classify(paths)["significant"]}


def installed(env, state_dir, here, run):
    """{owner/name: (checkout, its installed.json stamp or None, kind)} of the hub repos on this device."""
    default = instance.sibling_state_dirs(env)[0] if instance.name(env) else state_dir
    stamps, out = _read_json(installed_file(default)), {}
    for path, kind in hub_checkouts(here, env.get("HOME") or os.path.expanduser("~")):
        rc, url = _cmd(run, ["git", "-C", path, "config", "--get", "remote.origin.url"], env)
        if rc == 0:
            out[claude.parse_repo(url)] = (path, stamps.get(kind or "hub"), kind)
    return out


def _newest(gh, repo):
    """(the head commit of a repo's default branch, None), or (None, why it is unknown)."""
    rc, out = gh(repo, ["api", "repos/%s/commits/HEAD" % repo, "--jq", ".sha"])
    return (out.strip(), None) if rc == 0 else (None, "the version of %s cannot be read (%s)" % (repo, out))


def _not_live(pr, inst, env, run):
    """Why a merged PR's commit is not in the version that runs, or None."""
    path, stamp, kind = inst.get(agents.pr_repo(pr["url"]), (None, None, None))
    if stamp is None:
        return None
    head = "%s is merged as %s but not live: " % (pr["url"], str(pr["sha"])[:12])
    if stamp == "failed":
        return head + "the last install of it failed"
    if _cmd(run, ["git", "-C", path, "merge-base", "--is-ancestor", str(pr["sha"]), stamp], env)[0] != 0:
        return head + "%s runs" % stamp[:12]
    if kind == PLANNER:
        rc, state = _cmd(run, ["docker", "inspect", "-f", "{{.State.Status}}", CONTAINER], env)
        if rc != 0 or state != "running":
            return head + "the website container is %s" % (state or "missing")
    return None


def _problems(env, state_dir, lane, run):
    d = status.gather(state_dir, env, run=run, lane=lane)
    out = ["%s is %s" % (d["listener"]["unit"], d["listener"]["state"])] if d["listener"]["state"] == "failed" else []
    for i in d["update"]["instances"]:
        out += ["update %s: %s" % (i["instance"], item) for item in i["items"]]
    try:
        with open(connections_file(state_dir)) as f:
            items = json.load(f)
    except FileNotFoundError:
        items = []
    return out + d["errors"] + ["connection %s: %s: %s (%s)" % (i["name"], i["state"], i.get("last_error") or "", i["checked_at"])
                                for i in items if i["state"] != "connected"]


def facts(prs, gh, env, state_dir, lane=None, here=config.HERE, run=subprocess.run, repo=None):
    """{prs, waits, docs_only, versions, unrecorded, problems} of a job with these PR urls; `repo`: the job's own, tested
    when no PR merged. waits: why it is not ready to test, one line each; versions: {repo: the commit that runs};
    unrecorded: repos with no install stamp."""
    views, inst = [_pr(gh, u) for u in prs], installed(env, state_dir, here, run)
    waits, versions, unrecorded = [], {}, []
    merged = [p for p in views if p["state"] == "merged"]
    for p in views:
        if p["state"] == "unknown":
            waits.append("%s cannot be read (%s)" % (p["url"], p["why"]))
        elif p["state"] == "open":
            waits.append("%s is open" % p["url"])
        elif p["state"] == "merged" and not p["docs_only"]:
            why = _not_live(p, inst, env, run)
            waits += [why] if why else []
    shas = {agents.pr_repo(p["url"]): p["sha"] for p in sorted(merged, key=lambda p: p["merged_at"])}
    own = [repo] if repo and not merged else []
    for r in dict.fromkeys([agents.pr_repo(u) for u in prs] + own):
        stamp = inst.get(r, (None, None))[1]
        if stamp not in (None, "failed"):
            versions[r] = stamp
            continue
        unrecorded += [r] if stamp is None else []
        sha, why = (shas[r], None) if r in shas else _newest(gh, r)
        if why:
            waits.append(why)
        else:
            versions[r] = sha
    return {"prs": views, "waits": waits, "versions": versions, "unrecorded": unrecorded,
            "docs_only": bool(merged) and not waits and all(p["docs_only"] for p in merged),
            "problems": _problems(env, state_dir, lane, run)}


def scope(hub, job, repos_of, mode=None):
    """(the PR urls this check is about, the project or None). The one check of a managed project, at its end, is about
    every finished job of the project; `repos_of(job)` gives a job's repos. mode: the project's, when known. Only a managed
    project is read in full."""
    pid = job.get("project_id")
    project = hub.get_project(pid) if pid and (mode or hub.project_mode(pid)) == "managed" else {}
    ended = project.get("verify_requested_at") or project.get("state") == "done"
    if project.get("mode") != "managed" or not ended:
        return agents.job_prs(job, repos_of(job)), None
    others = [hub.job(j["id"]) for j in project["jobs"]
              if j["state"] == "done" and j["project_role"] != "plan" and j["id"] != job["id"]]
    return list(dict.fromkeys(u for j in [job] + others for u in agents.job_prs(j, repos_of(j)))), project


def decide(f, queued_at, now):
    """("release" | "settle" | "run", why) for a check queued at `queued_at` with these facts."""
    if f["waits"] and now - (seconds(queued_at) or 0) < WAIT_MAX:
        return "release", "; ".join(f["waits"])
    if f["docs_only"]:
        return "settle", "merged and live, nothing to run"
    return "run", "still not ready after 24 hours" if f["waits"] else "ready to test"


def gate(hub, check, f, now):
    """True when the Taskmaster must run on this claimed check; else the check is released or settled on the hub."""
    act, why = decide(f, check["queued_at"], now)
    if act == "release":
        hub.release_check(check["id"], check["token"], why)
    elif act == "settle":
        hub.settle_check(check["id"], {"token": check["token"], "outcome": "cannot_verify", "reason": why,
                                       "versions": f["versions"], "items": [], "cleaned_up": True})
    return act == "run"


def text(f, project=None):
    """The facts for the Taskmaster's prompt; what a device or a repo wrote is fenced as data. `project`: of `scope`."""
    lines = ["%s: %s%s" % (p["url"], p["state"], " as %s" % p["sha"] if p["sha"] else "") for p in f["prs"]]
    lines += ["The version of %s to test: %s%s" % (r, sha, " (no install record on this device)"
                                                   if r in f["unrecorded"] else "") for r, sha in f["versions"].items()]
    parts = ["\n".join(lines) or "The job has no pull request."]
    if project:
        parts.append("This is the only check of the finished project %s, and the pull requests above are those of all its "
                     "jobs. Test what the project's goal promises, across all of them, not only this job:\n%s"
                     % (project["id"], agents.data_block("goal", project.get("goal") or "(none)")))
    if f["waits"]:
        parts.append("Not ready:\n" + agents.data_block("not-ready", "\n".join(f["waits"])))
    if f["problems"]:
        parts.append("Problems on this device:\n" + agents.data_block("problems", "\n".join(f["problems"])))
    return "\n\n".join(parts)
