"""Per-device settings: $XDG_CONFIG_HOME/opsctl/settings.json (default ~/.config), or the file OPSCTL_SETTINGS names.

One XDG_CONFIG_HOME is one device profile: the ops-hub CLI keeps its device id and key under it too.

    {"lane": "personal" | "work" | "hub", the lane this device is registered to; null = any (old behaviour)
     "usage_threshold_pct": 90,              claims pause when a Claude usage window is this full (1-100)
     "github": {"default": "<login>" | null, the account for repos with no entry below
                "accounts": {"owner/repo": "<login>", "owner/*": "<login>"}},
     "work_root": "/abs/path" | "~/path" | null,  where job repos are cloned (<work_root>/<repo>); null = ~/code
     "max_builds": 2,                        Builders at once on this device (1-10); Qualifiers not counted
     "max_builds_per_repo": 3,               Builders at once on one repo (1-10); two jobs on one branch never run at once
     "planner_url": "https://..." | null,    the website, for job attachments (env OPS_PLANNER_URL wins); null = off
     "ci_fix_attempts": 3,                   tries on a job PR's red CI before the back-off doubles (1-10)
     "hub_deploy": false,                    personal lane, owner device: `opsctl update` deploys the ops-hub worker
                                             when its checkout moved (D1 backup, migrations, deploy, /health)
     "qa_kevin": false,                      QA Kevin reviews this lane's PR jobs too (opsctl/qa.py); the work lane
                                             always needs him, so false there changes nothing
     "standing_board_pm": true,              the project manager handles the events of standing boards (jobs without a
                                             project); false: BigBossSteven and Devops do, an AI-managed project keeps its own
     "agent_limits": true,                   listener-started agents run in a systemd user scope (opsctl/proc.py)
     "agent_memory_max_pct": 40,             one agent's MemoryMax, % of the PC's RAM (5-90)
     "agent_cpu_quota_pct": 50,              one agent's CPUQuota, % of all cores (5-100)
     "agents_memory_max_pct": 75,            all agents together (opsctl-agents.slice), % of RAM (5-95)
     "agents_cpu_quota_pct": 75,             all agents together, % of all cores (5-100)
     "context_sources": [],                  files or folders (top-level *.md) read in place as required context,
                                             after <settings dir>/context; "~" is expanded
     "owner_site_clients": [],               more Access client ids of the owner's own site (besides
                                             opsctl/agents.py OWNER_SITE_CLIENTS): their answers are the owner's
     "infra_caps": {...}}                    the work lane's infra gate (opsctl/infra.py); set any key to override:
        cost_usd_month: 25                   added cost over this needs the owner's approval
        grafana_free: {active_series: 10000, logs_gb_month: 50, traces_gb_month: 50}
                                             the Grafana Cloud free plan, a hard limit on all work-lane jobs combined
                                             (https://grafana.com/pricing/, checked 2026-12-07)
        grafana_baseline: {active_series: 0, logs_gb_month: 0, traces_gb_month: 0}
                                             the owner's Grafana usage outside these jobs; set it from the Grafana
                                             usage page, or the combined total counts it as 0

Only account names live here, never tokens. A missing file means all defaults.
"""
import copy
import json
import os
import re
import tempfile
import urllib.parse

LANES = ("personal", "work", "hub")
DEFAULTS = {"lane": None, "usage_threshold_pct": 90, "github": {"default": None, "accounts": {}}, "work_root": None, "max_builds": 2,
            "max_builds_per_repo": 3, "ci_fix_attempts": 3, "planner_url": None, "hub_deploy": False,
            "qa_kevin": False, "standing_board_pm": True, "agent_limits": True, "agent_memory_max_pct": 40, "agent_cpu_quota_pct": 50,
            "agents_memory_max_pct": 75, "agents_cpu_quota_pct": 75,
            "context_sources": [], "owner_site_clients": [],
            "infra_caps": {"cost_usd_month": 25,
                           "grafana_free": {"active_series": 10000, "logs_gb_month": 50, "traces_gb_month": 50},
                           "grafana_baseline": {"active_series": 0, "logs_gb_month": 0, "traces_gb_month": 0}}}
_PCT = {"agent_memory_max_pct": (5, 90), "agent_cpu_quota_pct": (5, 100), "agents_memory_max_pct": (5, 95),
        "agents_cpu_quota_pct": (5, 100)}
_LOGIN = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO_KEY = re.compile(r"^[A-Za-z0-9_.-]+/(?:\*|[A-Za-z0-9_.-]+)$")


class SettingsError(Exception):
    pass


def planner_url_ok(u):
    """True when u is https://<host> or http://127.0.0.1 itself, with no user@ and no whitespace or control chars:
    the planner Access secret goes with every request to it."""
    if not isinstance(u, str) or not u.isprintable() or " " in u:
        return False
    try:
        parts = urllib.parse.urlsplit(u)
        parts.port
    except ValueError:
        return False
    if "@" in parts.netloc:
        return False
    return (parts.scheme == "https" and bool(parts.hostname)) or \
        (parts.scheme == "http" and parts.hostname == "127.0.0.1")


def path(env=os.environ):
    if env.get("OPSCTL_SETTINGS"):
        return env["OPSCTL_SETTINGS"]
    base = env.get("XDG_CONFIG_HOME") or os.path.join(env.get("HOME") or os.path.expanduser("~"), ".config")
    return os.path.join(base, "opsctl", "settings.json")


def _read(p):
    try:
        with open(p) as f:
            data = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise SettingsError("%s: cannot read settings: %s" % (p, e))
    if not isinstance(data, dict):
        raise SettingsError("%s: settings must be a JSON object" % p)
    return data


def _check(p, s):
    if s["lane"] is not None and s["lane"] not in LANES:
        raise SettingsError("%s: lane must be personal, work or hub, not %r" % (p, s["lane"]))
    t = s["usage_threshold_pct"]
    if isinstance(t, bool) or not isinstance(t, int) or not 1 <= t <= 100:
        raise SettingsError("%s: usage_threshold_pct must be an integer 1-100, not %r" % (p, t))
    for k in ("max_builds", "max_builds_per_repo", "ci_fix_attempts"):
        m = s[k]
        if isinstance(m, bool) or not isinstance(m, int) or not 1 <= m <= 10:
            raise SettingsError("%s: %s must be an integer 1-10, not %r" % (p, k, m))
    cs = s["context_sources"]
    if not isinstance(cs, list) or not all(isinstance(x, str) and x and x.isprintable() for x in cs):
        raise SettingsError("%s: context_sources must be a list of non-empty paths without control characters, not %r" % (p, cs))
    oc = s["owner_site_clients"]
    if not isinstance(oc, list) or not all(isinstance(x, str) and x and x.isprintable() for x in oc):
        raise SettingsError("%s: owner_site_clients must be a list of Access client ids, not %r" % (p, oc))
    for k, (lo, hi) in _PCT.items():
        m = s[k]
        if isinstance(m, bool) or not isinstance(m, int) or not lo <= m <= hi:
            raise SettingsError("%s: %s must be an integer %d-%d, not %r" % (p, k, lo, hi, m))
    for k in ("hub_deploy", "qa_kevin", "standing_board_pm", "agent_limits"):
        if not isinstance(s[k], bool):
            raise SettingsError("%s: %s must be true or false, not %r" % (p, k, s[k]))
    u = s["planner_url"]
    if u is not None and not planner_url_ok(u):
        raise SettingsError("%s: planner_url must be https://<host> or http://127.0.0.1[:port][/path], without user@ "
                            "or spaces, not %r" % (p, u))
    w = s["work_root"]
    if w is not None and not (isinstance(w, str) and (w.startswith("/") or w.startswith("~/")) and len(w) > 2
                              and not any(ord(c) < 32 for c in w) and ".." not in w.split("/")
                              and os.path.normpath(w) != "/"):
        raise SettingsError("%s: work_root must be an absolute path or ~/path, not %r" % (p, w))
    _check_caps(p, s["infra_caps"])
    gh = s["github"]
    if not isinstance(gh, dict) or not isinstance(gh.get("accounts", {}), dict):
        raise SettingsError("%s: github must be {default, accounts}" % p)
    d = gh.get("default")
    if d is not None and not (isinstance(d, str) and _LOGIN.match(d)):
        raise SettingsError("%s: github.default must be a GitHub login, not %r" % (p, d))
    for k, v in gh.get("accounts", {}).items():
        if not _REPO_KEY.match(str(k)):
            raise SettingsError("%s: github.accounts key %r must be owner/repo or owner/*" % (p, k))
        if not (isinstance(v, str) and _LOGIN.match(v)):
            raise SettingsError("%s: github.accounts[%s] must be a GitHub login, not %r" % (p, k, v))


def _amount(v):
    return not isinstance(v, bool) and isinstance(v, (int, float)) and 0 <= v <= 1e9


def _check_caps(p, c):
    bad = "%s: infra_caps must be {cost_usd_month, grafana_free, grafana_baseline} of numbers 0-1e9, not %r" % (p, c)
    if not isinstance(c, dict) or set(c) - {"cost_usd_month", "grafana_free", "grafana_baseline"}:
        raise SettingsError(bad)
    if "cost_usd_month" in c and not _amount(c["cost_usd_month"]):
        raise SettingsError(bad)
    for k in ("grafana_free", "grafana_baseline"):
        g = c.get(k, {})
        if not isinstance(g, dict) or set(g) - {"active_series", "logs_gb_month", "traces_gb_month"} or \
                not all(_amount(v) for v in g.values()):
            raise SettingsError(bad)


def load(env=os.environ):
    p = path(env)
    data = _read(p)
    s = copy.deepcopy(DEFAULTS)
    for k in ("lane", "usage_threshold_pct", "work_root", "max_builds", "max_builds_per_repo", "ci_fix_attempts",
              "planner_url", "hub_deploy", "qa_kevin", "standing_board_pm", "agent_limits", "context_sources", "owner_site_clients", "infra_caps", *_PCT):
        if k in data:
            s[k] = data[k]
    if "github" in data:
        gh = data["github"]
        if not isinstance(gh, dict):
            raise SettingsError("%s: github must be {default, accounts}" % p)
        s["github"] = {"default": gh.get("default"), "accounts": gh.get("accounts") or {}}
    _check(p, s)
    return s


def save(env=os.environ, **updates):
    """Merge updates into the settings file (written 0600, atomically) and return the loaded result."""
    p = path(env)
    bad = sorted(set(updates) - set(DEFAULTS))
    if bad:
        raise SettingsError("%s: unknown settings %s" % (p, ", ".join(bad)))
    data = _read(p)
    data.update(updates)
    merged = copy.deepcopy(DEFAULTS)
    merged.update({k: v for k, v in data.items() if k in DEFAULTS})
    _check(p, merged)
    write_atomic(p, json.dumps(data, indent=1, sort_keys=True) + "\n")
    return load(env)


def limits(s, total_mem=None, cores=None):
    """The RAM/CPU caps for listener-started agents, from settings s and this PC's totals (or the ones given).
    cpu_quota_pct is systemd's CPUQuota (100 = one core); check_jobs is the parallelism a check (tests, build) gets."""
    mem = total_mem if total_mem is not None else os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    n = cores if cores is not None else os.cpu_count() or 1
    return {"memory_max_bytes": mem * s["agent_memory_max_pct"] // 100,
            "cpu_quota_pct": s["agent_cpu_quota_pct"] * n,
            "slice_memory_max_bytes": mem * s["agents_memory_max_pct"] // 100,
            "slice_cpu_quota_pct": s["agents_cpu_quota_pct"] * n,
            "check_jobs": max(1, n // (s["max_builds"] + 1))}


def write_atomic(p, text, mode=0o600):
    """Write text to p through a temp file in the same dir (made 0700 when missing), with this mode."""
    d = os.path.dirname(p) or "."
    os.makedirs(d, mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".opsctl-")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.chmod(tmp, mode)
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
