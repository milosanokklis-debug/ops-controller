"""The counts-only row for one agent run, for the hub's POST /runs (contract v3.18).

Only ids, role, times, outcome, the model name and numbers leave this module: never a prompt, transcript, result
text, path or secret. The body is built from an explicit allowlist (KEYS).

Counting rule (verified on real claude stream-json logs). One log can hold several {"type":"result"} lines.
- usage.{input_tokens,output_tokens,cache_read_input_tokens,cache_creation_input_tokens} and
  model_usage_since_last_result[<model>].costUSD cover only the work since the previous result line: they are summed.
- total_cost_usd and modelUsage are session-cumulative; a --resume carries them into the next log. They are never
  summed. Only when a result line has no model_usage_since_last_result is its cost the line's total_cost_usd minus
  the previous result line's total_cost_usd in the same log (first line: its own total_cost_usd).
- cost_usd is left out when the run's own cost is not known: a log without a result line, or a resumed run whose first
  result line has only the session's total.
- num_turns and duration_ms are summed over the result lines.
usage.read_stream is not used: it keeps only the last result of the last 2 MB. This reads the whole file line by
line and parses only lines holding a result. A cut last line, non-JSON lines and a log without a result are fine
(the other counts are 0). Runs from before this module are not backfilled: logs carry no role or job.
"""
import json
import os
import re

from opsctl.usage import utc

ROLES = ("qualifier", "builder", "steven", "devops", "console", "auditor", "qa-kevin", "scribe", "manager",
         "taskmaster", "pm")
HUB_ROLE = {"qa-kevin": "qa", "manager": "scribe", "pm": "scribe"}  # the hub's RUN_ROLES name for a listener role, where they differ
OUTCOMES = ("done", "error", "killed", "unknown")
KEYS = frozenset(("run_key", "role", "job_id", "started_at", "ended_at", "outcome", "model", "input_tokens",
                  "output_tokens", "cache_read_tokens", "cache_write_tokens", "num_turns", "duration_ms",
                  "cost_usd", "agent"))
_KEY = re.compile(r"^[A-Za-z0-9._:-]{1,100}$")
_MODEL = re.compile(r"^[\x21-\x7e]{1,64}$")
_AGENT = re.compile(r"^[a-z0-9][a-z0-9._:-]{0,63}$")  # contract v3.41
_TOKENS = (("input_tokens", "input_tokens"), ("output_tokens", "output_tokens"),
           ("cache_read_input_tokens", "cache_read_tokens"), ("cache_creation_input_tokens", "cache_write_tokens"))


def _n(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and x >= 0 else 0


def _results(path):
    """The parsed result lines of the whole log, in order."""
    out = []
    try:
        with open(path, "rb") as f:
            for raw in f:
                if b'"type":"result"' not in raw and b'"type": "result"' not in raw:
                    continue
                try:
                    d = json.loads(raw.decode("utf-8", "replace"))
                except ValueError:
                    continue  # a cut line
                if isinstance(d, dict) and d.get("type") == "result":
                    out.append(d)
    except OSError:
        pass
    return out


def _counts(results, resumed):
    c = {k: 0 for _, k in _TOKENS}
    c.update(num_turns=0, duration_ms=0)
    cost, by_model, prev = 0.0, {}, 0.0
    for r in results:
        u = r.get("usage") if isinstance(r.get("usage"), dict) else {}
        for src, dst in _TOKENS:
            c[dst] += int(_n(u.get(src)))
        c["num_turns"] += int(_n(r.get("num_turns")))
        c["duration_ms"] += int(_n(r.get("duration_ms")))
        m = r.get("model_usage_since_last_result")
        total = _n(r.get("total_cost_usd"))
        if isinstance(m, dict):
            line = 0.0
            for name, v in m.items():
                x = _n(v.get("costUSD")) if isinstance(v, dict) else 0
                by_model[name] = by_model.get(name, 0) + x
                line += x
        else:
            line = max(0.0, total - prev)
            for name in r["modelUsage"] if isinstance(r.get("modelUsage"), dict) else ():
                by_model.setdefault(name, 0)
        cost += line
        prev = total
    model = max(by_model, key=by_model.get) if by_model else None  # first of equals: dicts keep order
    if results and (not resumed or isinstance(results[0].get("model_usage_since_last_result"), dict)):
        c["cost_usd"] = round(cost, 6)
    return c, model if isinstance(model, str) and _MODEL.match(model) else None


def _outcome(results, killed):
    if not results:
        return "killed" if killed else "unknown"
    r = results[-1]
    return "error" if r.get("is_error") is True or str(r.get("subtype") or "").startswith("error") else "done"


def run_key(log_path):
    """The key of a run on the hub: its log's name. None without a log or when the name is not a valid key."""
    key = os.path.splitext(os.path.basename(str(log_path)))[0]
    return key if log_path and _KEY.match(key) else None


def run_report(role, job_id, log_path, started_at, ended_at=None, outcome=None, killed=False, agent=None, resumed=False):
    """The body for POST /runs, or None when there is nothing valid to send (no log, bad role).
    ended_at None gives the start row: no counts. Both rows name the agent definition that runs (v3.41), left out
    when it is not a valid name; the hub keeps it on the run. resumed: the run continued an earlier session (--resume).
    Times are epoch seconds."""
    key = run_key(log_path)
    if role not in ROLES or not key or started_at is None:
        return None
    body = {"run_key": key, "role": HUB_ROLE.get(role, role), "job_id": None if job_id is None else str(job_id),
            "started_at": utc(started_at)}
    if ended_at is not None:
        results = _results(log_path)
        counts, model = _counts(results, resumed)
        body.update(counts)
        body.update(ended_at=utc(ended_at), outcome=outcome if outcome in OUTCOMES else _outcome(results, killed))
        if model:
            body["model"] = model
    if isinstance(agent, str) and _AGENT.fullmatch(agent):
        body["agent"] = agent
    assert set(body) <= KEYS
    return body
