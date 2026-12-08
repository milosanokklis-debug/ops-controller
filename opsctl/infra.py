"""The work lane's infra gate: the Qualifier's estimate (hub field infra_estimate) against QA Kevin's final numbers
from the diff (infra_review), the cost cap and the Grafana free plan.

Cost over the cap (25 dollars a month) needs the owner's approval: on the estimate from the qualifying stage on (it
covers a final cost up to the approved estimate's), on the review, or BigBossSteven's approval quoted from the task.
Any other number over its estimate, or without a basis, needs an approval on the review. Grafana is a hard limit:
the baseline plus every other live work-lane job plus this one must stay within the free plan; no approval clears it.
Jobs of the hub and personal lanes, and work jobs qualified before the gate (no estimate), are never held.
"""

NUMBERS = ("cost_usd_month", "grafana_queries_day", "grafana_active_series", "grafana_logs_gb_month",
           "grafana_traces_gb_month", "storage_mb_month", "latency_ms_p95")
BASIS_OF = {"cost_usd_month": "cost", "grafana_queries_day": "grafana", "grafana_active_series": "grafana",
            "grafana_logs_gb_month": "grafana", "grafana_traces_gb_month": "grafana", "storage_mb_month": "storage",
            "latency_ms_p95": "latency"}
BASES = ("cost", "grafana", "storage", "latency")
GRAFANA = ("active_series", "logs_gb_month", "traces_gb_month")


def caps(settings):
    """The settings' infra_caps over the defaults (opsctl/settings.py), key by key."""
    from opsctl.settings import DEFAULTS
    d, s = DEFAULTS["infra_caps"], settings.get("infra_caps") or {}
    return {"cost_usd_month": s.get("cost_usd_month", d["cost_usd_month"]),
            "grafana_free": dict(d["grafana_free"], **(s.get("grafana_free") or {})),
            "grafana_baseline": dict(d["grafana_baseline"], **(s.get("grafana_baseline") or {}))}


def cost_needs_approval(numbers, c):
    return numbers["cost_usd_month"] > c["cost_usd_month"]


def grafana_total(numbers, others, c):
    """baseline + the other work-lane jobs (GET /infra/grafana-usage) + this job, per free-plan metric."""
    return {k: c["grafana_baseline"][k] + (others or {}).get(k, 0) + numbers["grafana_" + k] for k in GRAFANA}


def grafana_over(numbers, others, c):
    """The free-plan metrics the combined total goes over ([] when within)."""
    total = grafana_total(numbers, others, c)
    return [k for k in GRAFANA if total[k] > c["grafana_free"][k]]


def compare(estimate, final, basis):
    """{number: within | over | unexplained}: over when final > estimate, unexplained when its basis is empty."""
    return {k: "unexplained" if not str((basis or {}).get(BASIS_OF[k]) or "").strip()
            else "over" if final[k] > estimate[k] else "within" for k in NUMBERS}


def not_covered(status, approval):
    """The numbers not within that the approval leaves open: an approval quoted from the task covers cost only."""
    return {k: v for k, v in status.items() if v != "within" and not (
        approval and (approval.get("source") != "task" or k == "cost_usd_month"))}


def local_blocked(job, heads):
    """The holds that need no hub read: no QA Kevin infra review, or one not at the PR head."""
    rev = job.get("infra_review")
    if not rev:
        return "no QA Kevin infra review recorded (his final numbers come with his PASS)"
    if heads.get(rev.get("pr")) != rev.get("sha"):
        return "the QA Kevin infra review is stale: recorded at %s of %s, not the PR head (review again)" % (
            str(rev.get("sha"))[:12], rev.get("pr"))
    return None


def merge_blocked(job, others, c, heads):
    """None when the job may merge as far as infra goes, else why not. others: the other work-lane jobs' Grafana
    total; heads: {pr: head sha} of the PRs being merged."""
    est, rev = job.get("infra_estimate"), job.get("infra_review")
    if job.get("lane") != "work" or not est:
        return None
    why = local_blocked(job, heads)
    if why:
        return why
    final = rev["final"]
    over = grafana_over(final, others, c)
    if over:
        total = grafana_total(final, others, c)
        return "Grafana over the free plan with all work-lane jobs combined (cannot be approved): %s" % ", ".join(
            "%s %g > %g" % (k, total[k], c["grafana_free"][k]) for k in over)
    bad = not_covered(compare(est, final, rev.get("basis")), rev.get("approval"))
    if bad:
        return "final numbers not within the estimate and not approved: %s" % ", ".join(
            "%s %s (%g against %g)" % (k, v, final[k], est[k]) for k, v in bad.items())
    if cost_needs_approval(final, c) and not (est.get("approval") or rev.get("approval")):
        return "cost %g $/month is over the %g $/month cap and needs the owner's approval (or the task's)" % (
            final["cost_usd_month"], c["cost_usd_month"])
    return None


def table(job, others, c):
    """Markdown: each number's estimate and final, the combined Grafana total against the free plan, approvals."""
    est, rev = job.get("infra_estimate") or {}, job.get("infra_review") or {}
    final = rev.get("final") or {}
    status = compare(est, final, rev.get("basis")) if est and final else {}
    rows = ["| number | estimate | final | status |", "|---|---|---|---|"]
    for k in NUMBERS:
        rows.append("| %s | %s | %s | %s |" % (k, _n(est.get(k)), _n(final.get(k)), status.get(k, "-")))
    numbers = final or est
    if numbers:
        total = grafana_total(numbers, others, c)
        rows.append("")
        rows.append("Grafana, baseline + other work-lane jobs + this job, against the free plan: %s" % ", ".join(
            "%s %g/%g" % (k, total[k], c["grafana_free"][k]) for k in GRAFANA))
    rows.append("Cost cap: %g $/month. Approval: estimate %s, review %s" % (
        c["cost_usd_month"], _who(est.get("approval")), _who(rev.get("approval"))))
    return "\n".join(rows)


def helpmee_text(job, others, c, reason):
    return ("HELPMEE (infra overrun): %s\n\n%s\n\nApprove the cost on the job page (Approve cost) or with `opsctl "
            "console infra-approve %s`, then answer here (the answer resumes the Builder, who asks QA Kevin again), or "
            "answer which cheaper way to take. Grafana over the free plan cannot be approved: only a cheaper design "
            "clears it." % (reason, table(job, others, c), job.get("id")))


def _n(v):
    return "-" if v is None else "%g" % v


def _who(a):
    if not a:
        return "none"
    return "%s (%s)" % (a.get("by"), a.get("source"))
