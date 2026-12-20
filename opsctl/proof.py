"""Job proofs (hub v3.78): a Builder's machine-checkable evidence for each handoff step, Done-when item and its
simplicity check. `opsctl job proof run|add` records them; the merge and `done` hold until every one is proven.

A proof is `{step, kind, repo, sha, command, exit_code, excerpt, link}`. `step` is `1`..`n` (a handoff step),
`done:1`..`done:k` (a Done-when item in order), `simplicity`, or `qa` (QA Kevin's or the verifier's re-runs).
"""
import re

from opsctl import handoff

KINDS = ("test-red", "test-green", "lint", "typecheck", "ci", "commit", "screenshot", "command", "file",
         "simplicity", "rerun")
STEP = re.compile(r"[1-9]\d{0,2}|done:[1-9]\d{0,2}|simplicity|qa")
COMMAND_MAX, EXCERPT_MAX, LINK_MAX = 500, 2000, 500
LINK_ONLY_KINDS = ("screenshot", "file", "commit")
_PROOF_LINE = re.compile(r"(?m)^\s*(\*\*)?Proof:")


def enforced(job):
    """True for a job whose handoff has 'Proof:' lines (the template since v3.78); older jobs keep today's gates."""
    return bool(_PROOF_LINE.search(handoff._unfenced((job or {}).get("handoff") or "")))


def _passing(p):
    if p.get("kind") in ("test-red", "rerun"):
        return False
    return p.get("exit_code") == 0 or (p.get("exit_code") is None and p.get("kind") in LINK_ONLY_KINDS and bool(p.get("link")))


def missing(job, proofs, heads):
    """Why the job's proofs do not cover it yet, each reason naming its step ([] = proven). heads: {repo: PR head
    sha} for a PR job (a proof counts only at the head of its repo's PR; no repo: any head), None for a local job (no
    sha match). Every step and Done-when item needs a passing proof at a head; every step of a PR agent also a
    passing test-green run at a head and a failing test-red run (any sha); one simplicity proof at a head; a ui-* job one screenshot at a head."""
    job = job or {}
    agent = job.get("agent") or ""

    def at_head(p):
        if heads is None:
            return True
        if not p.get("sha"):
            return False
        return heads.get(p["repo"]) == p["sha"] if p.get("repo") else p["sha"] in heads.values()

    def need(step, what):
        mine = [p for p in proofs if p.get("step") == step and _passing(p)]
        if any(at_head(p) for p in mine):
            return []
        if mine:
            return ["%s: stale proof (at %s, not the PR head)" % (what, (mine[-1].get("sha") or "no sha")[:12])]
        return ["%s: no passing proof" % what]

    out = []
    for i in range(1, handoff.steps(job.get("handoff")) + 1):
        out += need(str(i), "step %d" % i)
        if agent != "local-builder" and not any(p.get("step") == str(i) and p.get("kind") == "test-green" and _passing(p)
                                                and at_head(p) for p in proofs):
            out.append("step %d: no passing test-green run at the head" % i)
        if agent != "local-builder" and not any(p.get("step") == str(i) and p.get("kind") == "test-red"
                                                and p.get("exit_code") not in (None, 0) for p in proofs):
            out.append("step %d: no failing test-red run (write the test first)" % i)
    for j in range(1, handoff.done_items(job.get("handoff")) + 1):
        out += need("done:%d" % j, "done:%d" % j)
    out += need("simplicity", "simplicity")
    if agent.startswith("ui-") and not any(p.get("kind") == "screenshot" and at_head(p) for p in proofs):
        out.append("ui: no screenshot proof at the PR head")
    return out
