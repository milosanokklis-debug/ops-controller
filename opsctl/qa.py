"""QA Kevin, the final reviewer of a job's PRs, kept as fixed-format progress entries on the hub job (no hub fields).

The Builder asks for him with `opsctl job qa-request --pr <url> --sha <head>`, which posts
    qa: request sha=<head sha> pr=<PR url>
and Kevin answers with `opsctl job qa --verdict PASS|FAIL --pr <url> --sha <head>`, which posts
    qa: verdict=PASS|FAIL sha=<head sha> pr=<PR url>
The latest verdict for a PR counts, only while the PR's head is still that sha, and only with a proof record of
kind `qa` at that sha (hub v3.82; a verdict without one is unproven). `opsctl job progress` refuses any
text starting with `qa:` (gate.reserved). He is required for every PR job of the work and hub lanes, and in the personal lane
when the `qa_kevin` setting is true; for a job of an AI-managed project only when a PR is risky, in every lane (`why`).
"""
import re

from opsctl import proof, risk

_REQUEST = re.compile(r"qa: request sha=([0-9a-f]{40,64}) pr=(\S+)")
_VERDICT = re.compile(r"qa: verdict=(PASS|FAIL) sha=([0-9a-f]{40,64}) pr=(\S+)")


BY_LANE = "the job's lane"  # why() outside AI-managed projects


def request_entry(pr, sha):
    return "qa: request sha=%s pr=%s" % (sha, pr)


def verdict_entry(verdict, pr, sha):
    return "qa: verdict=%s sha=%s pr=%s" % (verdict, sha, pr)


def required(job, s):
    """True when the job's PRs need QA Kevin's PASS: not a local job, and the job's lane (else the settings lane) is
    work or hub, or the qa_kevin setting is on. s: the settings (lane, qa_kevin)."""
    j = job or {}
    if j.get("agent") == "local-builder":
        return False
    return (j.get("lane") or s.get("lane")) in ("work", "hub") or s.get("qa_kevin") is True


def why(job, s, managed, gh, heads):
    """Why the job's PRs need QA Kevin's PASS, or None: the one rule of `opsctl job` and the listener. managed: the job
    belongs to an AI-managed project, where only risk decides; elsewhere `required`. gh: a ci.Reads. heads: {pr: head sha}
    of every PR of the job, None for a PR that cannot be read. The changed files are read only when nothing else decides."""
    if not managed:
        return BY_LANE if required(job, s) else None
    if (job or {}).get("agent") == "local-builder":
        return None
    known = risk.reason(job, [])
    if known:
        return known
    lists = [head and gh.files(pr, head) for pr, head in heads.items()]
    return risk.reason(job, None if None in lists else [f for files in lists for f in files])


def _texts(job):
    return [str(p.get("text") or "") for p in (job or {}).get("progress") or [] if isinstance(p, dict)]


def requests(job):
    """{pr: sha} of each PR's latest request, in the order the PRs were first asked for."""
    out = {}
    for t in _texts(job):
        m = _REQUEST.fullmatch(t)
        if m:
            out[m.group(2)] = m.group(1)
    return out


def _verdicts(job, pr):
    return [(m.group(1), m.group(2)) for m in map(_VERDICT.fullmatch, _texts(job)) if m and m.group(3) == pr]


def _order(job, pr):
    """(requests, last request index, last verdict index) for pr, by progress order."""
    n, req, ver = 0, -1, -1
    for i, t in enumerate(_texts(job)):
        m, v = _REQUEST.fullmatch(t), _VERDICT.fullmatch(t)
        if m and m.group(2) == pr:
            n, req = n + 1, i
        elif v and v.group(3) == pr:
            ver = i
    return n, req, ver


def request_count(job, pr):
    """How many requests for pr the job has posted."""
    return _order(job, pr)[0]


def pending(job):
    """[(pr, sha)]: each PR whose latest request comes after its latest verdict, in progress order."""
    return [(pr, sha) for pr, sha in requests(job).items() if _order(job, pr)[1] > _order(job, pr)[2]]


def check(job, pr, head, proofs):
    """None when the latest QA Kevin verdict for pr is PASS at head with a `qa` proof record there; else why the merge
    holds. proofs: the job's proof records; None for a done job's merged PR (a verdict is never refused after the
    fact)."""
    vs = _verdicts(job, pr)
    if not vs:
        return "no QA Kevin verdict recorded for %s (opsctl job qa-request after green CI)" % pr
    verdict, sha = vs[-1]
    if verdict != "PASS":
        return "the latest QA Kevin verdict for %s is %s at %s (fix his findings, then qa-request again)" % (
            pr, verdict, sha[:12])
    if sha != head:
        return "the QA Kevin PASS for %s is stale: recorded at %s, the PR head is now %s (qa-request again)" % (
            pr, sha[:12], head[:12])
    if proofs is not None and not proof.proven(proofs, "qa", head):
        return ("proof: the QA Kevin PASS for %s at %s is unproven: no qa proof record at that sha (he records the verdict "
                "again with --proof-file)" % (pr, head[:12]))
    return None
