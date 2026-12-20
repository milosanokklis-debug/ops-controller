"""The critical-mode merge gate, kept as fixed-format progress entries on the hub job (no hub fields).

`opsctl job review --review PASS|FAIL --verdict PASS|FAIL --sha <head>` writes one entry per PR:
    gate: review=PASS verdict=PASS sha=<head sha> pr=<PR url>
and a local job (no PR) writes `gate: review=PASS verdict=PASS pr=local`. The latest entry for a PR counts; it holds
only while the PR's head is still that sha, and only with a proof record of kind `review` at that sha (hub
v3.81; a local job: any review record). A gate without one is unproven. `opsctl job progress` refuses any text in this format.
"""
import re

from opsctl import proof

LOCAL = "local"
VALUES = ("PASS", "FAIL")
SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_ENTRY = re.compile(r"gate: review=(PASS|FAIL) verdict=(PASS|FAIL)(?: sha=([0-9a-f]{40,64}))? pr=(\S+)")


def entry(review, verdict, pr, sha=None):
    return "gate: review=%s verdict=%s%s pr=%s" % (review, verdict, " sha=%s" % sha if sha else "", pr)


def reserved(text):
    """True for text that would read as a gate or QA entry (opsctl/qa.py); only `review`, `qa-request` and `qa`
    may post those."""
    return str(text).lstrip().lower().startswith(("gate:", "qa:"))


def mode(job):
    """critical or light; a job with no mode or an unknown one (a hub before v3.21) reads light."""
    return "critical" if (job or {}).get("mode") == "critical" else "light"


def check(job, pr, head, proofs):
    """None when the latest gate entry for pr has review and verdict PASS at head (None: a local job, no sha) and a
    `review` proof record there; else why the gate holds. proofs: the job's proof records; None for a done job's
    merged PR (a verdict is never refused after the fact)."""
    latest = None
    for p in (job or {}).get("progress") or []:
        m = _ENTRY.fullmatch(str(p.get("text") or "")) if isinstance(p, dict) else None
        if m and m.group(4) == pr:
            latest = m
    if latest is None:
        return "no review and verdict recorded for %s (opsctl job review --review --verdict)" % pr
    review, verdict, sha = latest.group(1), latest.group(2), latest.group(3)
    if review != "PASS" or verdict != "PASS":
        return "the latest gate for %s is review=%s verdict=%s" % (pr, review, verdict)
    if head is not None and sha != head:
        return "the verdict for %s is stale: recorded at %s, the PR head is now %s (review and verify again)" % (
            pr, (sha or "?")[:12], head[:12])
    if proofs is not None and not proof.proven(proofs, "review", head):
        return ("proof: the gate for %s is unproven: no review proof record at %s (record it again with --proof-file)"
                % (pr, (head or "the job")[:12]))
    return None
