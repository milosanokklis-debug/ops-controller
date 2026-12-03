"""Projects phase 3: is a lane's project share of this week's Claude usage at its cap?

share = weekly pct x (cost of the lane's plan and section runs / cost of all its runs) since the week began.
Missing data never blocks; a cap of 0 blocks whenever there is a weekly reading.
"""


def check(weekly, summary, cap_pct):
    """{blocked, share, until}: weekly is Usage.weekly(), summary the hub's runs summary, cap_pct the lane's setting."""
    out = {"blocked": False, "share": None, "until": None}
    if weekly is None or cap_pct is None:
        return out
    total = summary["totals"]["cost_usd"] if summary else 0
    if total > 0:
        out["share"] = weekly["pct"] * summary["projects"]["cost_usd"] / total
    if cap_pct <= 0 or (out["share"] is not None and out["share"] >= cap_pct):
        out.update(blocked=True, until=weekly["resets_at"])
    return out
