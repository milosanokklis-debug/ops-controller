"""Job proofs (hub v3.78): a Builder's machine-checkable evidence for each handoff step, Done-when item and its
simplicity check. `opsctl job proof run|add` records them; the merge and `done` hold until every one is proven.

A proof is `{step, kind, repo, sha, command, exit_code, excerpt, link}`. `step` is `1`..`n` (a handoff step),
`done:1`..`done:k` (a Done-when item in order), `simplicity`, or `qa` (QA Kevin's or the verifier's re-runs).

A claim proof (hub v3.82) backs a verdict, finding, answer or fix of any judging agent: a JSON file of 1 to 10 items,
at most CLAIM_MAX characters once each excerpt is cut to its EXCERPT_ITEM_MAX tail. An item is one of
    {"kind": "cmd", "command": "...", "exit": 0, "excerpt": "..."}
    {"kind": "ref", "ref": "path/to/file.py:12[-20]", "excerpt": "..."}
    {"kind": "metric", "name": "...", "before": 1.0, "after": 0.0}   (after optional)
    {"kind": "link", "url": "https://..."}
"""
import json
import re

from opsctl import handoff

KINDS = ("test-red", "test-green", "lint", "typecheck", "ci", "commit", "screenshot", "command", "file",
         "simplicity", "rerun")
STEP = re.compile(r"[1-9]\d{0,2}|done:[1-9]\d{0,2}|simplicity|qa")
COMMAND_MAX, EXCERPT_MAX, LINK_MAX = 500, 2000, 500
LINK_ONLY_KINDS = ("screenshot", "file", "commit")
_PROOF_LINE = re.compile(r"(?m)^\s*(\*\*)?Proof:")
CLAIM_MAX, CLAIM_ITEMS, EXCERPT_ITEM_MAX = 4000, 10, 600
CLAIM_KINDS = {"cmd": ({"command", "exit"}, {"excerpt"}), "ref": ({"ref"}, {"excerpt"}),
               "metric": ({"name", "before"}, {"after"}), "link": ({"url"}, set())}
_REF = re.compile(r"[^\s:]+:[1-9]\d*(-[1-9]\d*)?")
_CLAIM = re.compile(r"(?i)\b(works|working|fixed|passes|passed|pass|safe|green|verified|resolved)\b")


class Refused(Exception):
    pass


def claims(text):
    """The first claim word in text (works, fixed, passes, safe, green, ...), which then needs a proof; else None."""
    m = _CLAIM.search(text or "")
    return m and m.group(0)


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def is_ref(text):
    """Whether text is path:line or path:line-line."""
    return bool(_REF.fullmatch(text))


def claim_item(i, it):
    if not isinstance(it, dict) or it.get("kind") not in CLAIM_KINDS:
        raise Refused("item %d: unknown kind %r (cmd, ref, metric or link)" % (i, it.get("kind") if isinstance(it, dict) else it))
    need, may = CLAIM_KINDS[it["kind"]]
    if need - set(it):
        raise Refused("item %d (%s): missing %s" % (i, it["kind"], ", ".join(sorted(need - set(it)))))
    if set(it) - need - may - {"kind"}:
        raise Refused("item %d (%s): unknown %s" % (i, it["kind"], ", ".join(sorted(set(it) - need - may - {"kind"}))))
    for k in ("command", "excerpt", "ref", "name", "url"):
        if k in it and not isinstance(it[k], str):
            raise Refused("item %d: %s must be text" % (i, k))
    if it["kind"] == "cmd" and (not it["command"].strip() or type(it["exit"]) is not int):
        raise Refused("item %d (cmd): needs a command and an integer exit code" % i)
    if it["kind"] == "ref" and not is_ref(it["ref"]):
        raise Refused("item %d (ref): %r is not path:line or path:line-line" % (i, it["ref"][:80]))
    if it["kind"] == "metric" and not (it["name"].strip() and _number(it["before"]) and _number(it.get("after", 0))):
        raise Refused("item %d (metric): needs a name and numbers before (and after)" % i)
    if it["kind"] == "link" and not re.match(r"https?://\S+$", it["url"]):
        raise Refused("item %d (link): the url must be http(s)" % i)
    return dict(it, excerpt=it["excerpt"][-EXCERPT_ITEM_MAX:]) if "excerpt" in it else dict(it)


def parse_claim_proof(path):
    """The items of a claim-proof file, each excerpt cut to its tail; Refused names the file's or the item's fault."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except OSError as e:
        raise Refused("cannot read the proof file: %s" % e)
    except ValueError as e:
        raise Refused("the proof file is not JSON: %s" % e)
    if not isinstance(data, list) or not 1 <= len(data) <= CLAIM_ITEMS:
        raise Refused("the proof file must be a JSON list of 1 to %d items" % CLAIM_ITEMS)
    items = [claim_item(i, it) for i, it in enumerate(data, 1)]
    if len(json.dumps(items)) > CLAIM_MAX:
        raise Refused("the proof is over %d characters (cut the excerpts)" % CLAIM_MAX)
    return items


def enforced(job):
    """True for a job whose handoff has 'Proof:' lines (the template since v3.78); older jobs keep today's gates."""
    return bool(_PROOF_LINE.search(handoff._unfenced((job or {}).get("handoff") or "")))


def _passing(p):
    if p.get("kind") in ("test-red", "rerun"):
        return False
    return p.get("exit_code") == 0 or (p.get("exit_code") is None and p.get("kind") in LINK_ONLY_KINDS and bool(p.get("link")))


def after_merge_open(job, proofs):
    """The keys of the job's after-merge items (hub v3.101) that hold `done`: one passing proof with its key proves an
    item, at any sha. The hub holds `done` by the same rule."""
    proven_keys = {p.get("step") for p in proofs if _passing(p)}
    return [key for key in (job or {}).get("after_merge") or [] if key not in proven_keys]


def item_states(job, proofs):
    """[(key, title, "proven" | "failed" | "not run")] for each step and Done-when item of a local job's handoff. A
    test-red run is meant to fail and a rerun is a reviewer's: neither says the item ran."""
    out = []
    for key, title in handoff.items((job or {}).get("handoff")):
        mine = [p for p in proofs if p.get("step") == key and p.get("kind") not in ("test-red", "rerun")]
        out.append((key, title, "proven" if any(_passing(p) for p in mine) else "failed" if any(p.get("exit_code") for p in mine)
                    else "not run"))
    return out


def missing(job, proofs, heads):
    """Why the job's proofs do not cover it yet, each reason naming its step ([] = proven). heads: {repo: PR head
    sha} for a PR job (a proof counts only at the head of its repo's PR; no repo: any head), None for a local job (no
    sha match). Every step and Done-when item needs a passing proof at a head; every step of a PR agent also a
    passing test-green run at a head and a failing test-red run (any sha), unless its `Files:` line says none;
    one simplicity proof at a head; a ui-* job one screenshot at a head.
    The after-merge items are left out: see after_merge_open."""
    job = job or {}
    agent = job.get("agent") or ""
    later = job.get("after_merge") or []
    no_files = handoff.record_only(job.get("handoff"))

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
        if str(i) in later:
            continue
        out += need(str(i), "step %d" % i)
        if i in no_files:
            continue
        if agent != "local-builder" and not any(p.get("step") == str(i) and p.get("kind") == "test-green" and _passing(p)
                                                and at_head(p) for p in proofs):
            out.append("step %d: no passing test-green run at the head" % i)
        if agent != "local-builder" and not any(p.get("step") == str(i) and p.get("kind") == "test-red"
                                                and p.get("exit_code") not in (None, 0) for p in proofs):
            out.append("step %d: no failing test-red run (write the test first)" % i)
    for j in range(1, handoff.done_items(job.get("handoff")) + 1):
        if "done:%d" % j not in later:
            out += need("done:%d" % j, "done:%d" % j)
    out += need("simplicity", "simplicity")
    if agent.startswith("ui-") and not any(p.get("kind") == "screenshot" and at_head(p) for p in proofs):
        out.append("ui: no screenshot proof at the PR head")
    return out


def verdict_problem(items, passing):
    """Why items cannot back the verdict (None when they can): a PASS shows a command that ran clean, a FAIL points
    at the fault (a path:line or a failing command)."""
    if passing and not any(i["kind"] == "cmd" and i["exit"] == 0 for i in items):
        return "a PASS needs a cmd item with exit 0 (the check you ran)"
    if not passing and not any(i["kind"] == "ref" or (i["kind"] == "cmd" and i["exit"] != 0) for i in items):
        return "a FAIL needs a ref item (path:line) or a cmd item with a non-zero exit"
    return None


def claim_record(kind, step, items, sha=None, repo=None, link=None):
    """One hub proof record (kind qa, review, answer or fix) holding the claim proof's items as its excerpt."""
    cmd = next((i for i in items if i["kind"] == "cmd"), None)
    return {"step": step, "kind": kind, "sha": sha, "repo": repo, "link": link, "excerpt": json.dumps(items),
            "command": cmd and cmd["command"][:COMMAND_MAX], "exit_code": cmd and cmd["exit"]}


def proven(proofs, kind, sha):
    """True when proofs hold a record of kind at sha (sha None: any)."""
    return any(p.get("kind") == kind and (sha is None or p.get("sha") == sha) for p in proofs or [])
