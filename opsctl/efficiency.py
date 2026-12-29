"""Is a job far slower than similar jobs, or did it fail twice the same way? No hub calls: the listener's side is
opsctl/listen/efficiency.py. Rows are those of GET /jobs/history?detail=1 (hub v3.114); a number the hub does not know
is None and is left out of the comparison."""
import hashlib
import re
import statistics

MIN_SIMILAR = 5  # fewer similar jobs say nothing
TIMES = 2        # far beyond: more than this many times the upper quartile of the similar jobs...
MEASURES = {     # measure -> (field, at least this much over their median, unit)
    "build": ("builder_minutes", 30, " min"),
    "ci": ("ci_runs", 3, " CI runs"),
    "retries": ("retries", 3, " retries"),
}
ROW_KEYS = ("id", "repo", "agent", "estimate", "builder_minutes", "ci_runs", "retries", "cost_usd")
LEASE_RAN_OUT = "the lease ran out: the device or its agent stopped answering"


def _size(job):
    return (job.get("estimate") or {}).get("bucket")


def _similar(job, rows, field):
    """The field's values of the done jobs with the same repo, agent and size, else of the same size; [] below MIN_SIMILAR."""
    rows = [r for r in rows if _size(job) and _size(r) == _size(job) and r["id"] != job["id"] and r.get(field) is not None]
    own = [r for r in rows if (r["repo"], r["agent"]) == (job.get("repo"), job.get("agent"))]
    group = own if len(own) >= MIN_SIMILAR else rows
    return [r[field] for r in group] if len(group) >= MIN_SIMILAR else []


def _upper(values):
    return statistics.quantiles(values, n=4, method="inclusive")[2]


def _over(job, rows, measure, value):
    """How far value is over what is still normal, as a ratio above 0; 0 when it is normal or cannot be compared."""
    field, margin, _ = MEASURES[measure]
    values = _similar(job, rows, field)
    if value is None or not values:
        return 0
    high = TIMES * _upper(values)
    least = statistics.median(values) + margin
    return value / max(high, least) if value > high and value >= least else 0


def comparable(job, rows):
    return any(_similar(job, rows, field) for field, _, _ in MEASURES.values())


def builds_too_long(job, minutes, rows):
    return _over(job, rows, "build", minutes) > 0


def signal(cause, job, numbers, rows, failure=""):
    """{cause, evidence, minutes, usd}: the last two over the median of the similar jobs, never below 0."""
    def over(field):
        values = _similar(job, rows, field)
        return round(max(0, numbers[field] - statistics.median(values)), 2) if values and numbers.get(field) is not None else 0
    return {"cause": cause, "evidence": failure + _compared(job, numbers, rows),
            "minutes": over("builder_minutes"), "usd": over("cost_usd")}


def _compared(job, numbers, rows):
    """One line per number, against the similar jobs."""
    lines = []
    unpriced = numbers.get("runs_without_cost") or 0  # hub v3.120
    usd = " USD" + (", %d run%s without a cost" % (unpriced, "" if unpriced == 1 else "s") if unpriced else "")
    for field, unit in [(field, unit) for field, _, unit in MEASURES.values()] + [("cost_usd", usd)]:
        values = _similar(job, rows, field)
        if numbers.get(field) is not None:
            lines.append("%.10g%s; %s" % (numbers[field], unit, "%d similar jobs: median %g, upper quartile %g" % (
                len(values), statistics.median(values), _upper(values))
                if values else "too few similar jobs"))
        elif field == "cost_usd" and unpriced:
            lines.append("unknown" + usd)
    return "\n".join(lines)


def slow(job, numbers, rows):
    """The signal when the job is far beyond similar jobs in one measure, else None."""
    over = {m: _over(job, rows, m, numbers.get(field)) for m, (field, _, _) in MEASURES.items()}
    worst = max(over, key=over.get)
    if not over[worst]:
        return None
    return signal("slow:%s:%s:%s" % (job.get("repo"), job.get("agent"), worst), job, numbers, rows)


def repeat_cause(text):
    """The cause of a failure from its text without paths, ids, numbers and times; None when nothing is left of it."""
    text = re.sub(r"\S*/\S*", " ", str(text or ""))
    words = re.findall(r"[^\W_]+", re.sub(r"[\w-]*\d[\w:.-]*", " ", text).lower())
    return "repeat:" + hashlib.sha256(" ".join(words).encode()).hexdigest()[:12] if words else None
