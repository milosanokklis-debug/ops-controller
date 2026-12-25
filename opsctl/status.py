"""`opsctl status`: one read-only view of the listener, its slots, update state, dropped reports and the checkout.

Nothing here writes, restarts or calls the hub (unless a hub object is passed: `--hub`). Every reader degrades to a
field plus an `errors` entry; gather never raises.
"""
import json
import os
import subprocess
import threading
import time

from opsctl import autostart, config, device, instance, proc, state, updater
from opsctl.outbox import Outbox

PROBE = 0.8  # seconds for each subprocess (systemctl, git)


def par(fns, deadline):
    """Run the callables concurrently; a list of results, None for one that raised or missed the deadline."""
    out = [None] * len(fns)

    def work(i, fn):
        try:
            out[i] = fn()
        except Exception:
            out[i] = None
    ts = [threading.Thread(target=work, args=(i, f), daemon=True) for i, f in enumerate(fns)]
    end = time.monotonic() + deadline
    for t in ts:
        t.start()
    for t in ts:
        t.join(max(0.0, end - time.monotonic()))
    return [None if t.is_alive() else out[i] for i, t in enumerate(ts)]


def _pid(v):
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _alive(alive, pid, sid):
    if pid is None:
        return None
    try:
        return bool(alive(pid, sid))
    except Exception:
        return None


def _slots(d, alive, errors):
    ls = d.get("listener")
    ls = ls if isinstance(ls, dict) else {}
    slots, aux = [], []
    raw = ls.get("slots")
    for jid, s in sorted(raw.items(), key=lambda kv: str(kv[0])) if isinstance(raw, dict) else []:
        if not isinstance(s, dict):
            errors.append("slot %s is not an object" % jid)
            continue
        pid = _pid(s.get("pid"))
        if s.get("pid") is not None and pid is None:
            errors.append("slot %s has a bad pid" % jid)
        repos = s.get("repos")
        slots.append({"job_id": str(s.get("job_id") or jid), "role": s.get("role"), "state": s.get("state"),
                      "repos": [str(r) for r in repos] if isinstance(repos, list) else [], "pid": pid,
                      "alive": _alive(alive, pid, s.get("session_id")), "cwd": s.get("cwd"), "why": s.get("why")})
    raw = ls.get("aux")
    for key, s in sorted(raw.items(), key=lambda kv: str(kv[0])) if isinstance(raw, dict) else []:
        if not isinstance(s, dict):
            errors.append("aux %s is not an object" % key)
            continue
        pid = _pid(s.get("pid"))
        aux.append({"job_id": s.get("job_id"), "role": s.get("role"), "pid": pid,
                    "alive": _alive(alive, pid, s.get("session_id"))})
    saved = ls.get("saved_at")
    return slots, aux, saved if isinstance(saved, (int, float)) and not isinstance(saved, bool) else None


def _dropped(sd, errors):
    """(count, last non-empty line) of outbox/dropped.log; counts in chunks, reads only the tail for the line."""
    p = os.path.join(sd, "outbox", "dropped.log")
    try:
        n, size, last_nl = 0, os.path.getsize(p), b"\n"
        with open(p, "rb") as f:
            while True:
                b = f.read(1 << 20)
                if not b:
                    break
                n += b.count(b"\n")
                last_nl = b[-1:]
            if size and last_nl != b"\n":
                n += 1
            f.seek(max(0, size - 4096))
            lines = [x for x in f.read().decode(errors="replace").splitlines() if x.strip()]
        return n, lines[-1] if lines else None
    except FileNotFoundError:
        return 0, None
    except OSError as e:
        errors.append("dropped.log unreadable: %s" % e.strerror)
        return 0, None


def _rows(d, key):
    return [r for r in d.get(key) or [] if isinstance(r, dict)] if isinstance(d.get(key), list) else []


def _pass(name, d, causes):
    """One instance's last pass: its failed or skipped repos and steps, controller sha, next retry, notice jobs."""
    items = ["%s: %s: %s" % (r.get("name"), r.get("result"), r.get("fix") or r.get("detail") or "")
             for key in ("repos", "steps") for r in _rows(d, key)
             if r.get("result") == "failed" or str(r.get("result", "")).startswith("skipped")]
    versions = d.get("versions") if isinstance(d.get("versions"), dict) else {}
    mine = versions.get(name) if isinstance(versions.get(name), dict) else {}
    retry = d.get("retry") if isinstance(d.get("retry"), dict) else {}
    return {"instance": name, "finished_at": d.get("finished_at"), "trigger": d.get("trigger"),
            "status": d.get("status"), "controller": mine.get("ops-controller"), "next_retry": retry.get("next_at"),
            "items": items, "notices": sorted(str(c.get("board_job")) for c in causes.values()
                                              if isinstance(c, dict) and c.get("board_job"))}


def _update(sd, env, errors):
    """This instance's summary, plus every instance's last pass (this one first)."""
    p = updater.last_file(sd)
    d = updater._read_json(p)
    if not d and os.path.exists(p):
        errors.append("update/last.json unreadable")
    n = len([r for r in _rows(d, "repos") if str(r.get("result", "")).startswith("skipped")])
    try:
        own = instance.name(env) or "default"
    except ValueError:
        own = "default"
    found = [(own, sd)] + [(instance.of_state_dir(env, s) or "default", s) for s in instance.sibling_state_dirs(env)]
    rows = [_pass(name, last, updater._read_json(updater.causes_file(s))) for name, s in found
            for last in [updater._read_json(updater.last_file(s))] if last]
    shas = {r["controller"] for r in rows if r["controller"]}
    return {"status": d.get("status"), "finished_at": d.get("finished_at"), "skipped": n, "instances": rows,
            "differs": len(shas) > 1}


def hub_view(hub):
    """One read-only GET (hub built with outbox=None, so nothing is queued or flushed)."""
    try:
        jobs = [{"id": j.get("id"), "state": j.get("state")} for j in hub.jobs(open_only=True) if isinstance(j, dict)]
        return {"ok": True, "jobs": jobs, "error": None}
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "jobs": None, "error": str(e)[:120]}


def gather(state_dir, env, here=config.HERE, run=subprocess.run, alive=proc.is_ours, hub=None, deadline=1.5,
           lane=None):
    errors = []
    try:
        d = state.load(state_dir)
        if not d and os.path.exists(os.path.join(state_dir, state.FILE)):
            errors.append("state.json unreadable")
    except Exception as e:  # noqa: BLE001
        d = {}
        errors.append("state.json: %s" % e)

    def cmd(argv, any_rc=False):
        p = run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=PROBE)
        return (p.stdout or "").strip() if any_rc or p.returncode == 0 else None

    try:
        lu = updater.listener_unit(env)
    except ValueError as e:
        lu = updater.LISTENER
        errors.append(str(e))
    unit, sha, br, auto = par([
        lambda: cmd(["systemctl", "--user", "is-active", lu], True),
        lambda: cmd(["git", "-C", here, "rev-parse", "--short", "HEAD"]),
        lambda: cmd(["git", "-C", here, "rev-parse", "--abbrev-ref", "HEAD"]),
        lambda: autostart.check(run, device.user_name(env), lane, env=env, timeout=PROBE, deadline=deadline)],
        deadline)
    unit = unit if unit in ("active", "inactive", "failed") else "unknown"
    slots, aux, saved = _slots(d, alive, errors)
    dn, dlast = _dropped(state_dir, errors)
    out = {"listener": {"unit": lu, "state": unit, "saved_at": saved},
           "slots": slots, "aux": aux,
           "builders_live": [s["pid"] for s in slots if s["role"] == "builder" and s["alive"]],
           "update": _update(state_dir, env, errors),
           "outbox": {"pending": Outbox(os.path.join(state_dir, "outbox")).count(), "dropped": dn,
                      "dropped_last": dlast},
           "controller": {"path": here, "head": sha or None, "branch": br or None},
           "autostart": auto, "hub": None, "errors": errors}
    out["hub"] = hub_view(hub) if hub is not None else None
    return out


def _printable(lines):
    return ["".join(c if c.isprintable() else " " for c in line) for line in lines]


def job_lines(d):
    """The `job <id>: <role> <state> in <cwd> (...)` lines for state.status_text."""
    lines = []
    for s in d["slots"]:
        extra = []
        if s["repos"]:
            extra.append("repo%s %s" % ("s" if len(s["repos"]) > 1 else "", ", ".join(s["repos"])))
        if s["pid"] is not None:
            extra.append("pid %d %s" % (s["pid"], "live" if s["alive"] else "gone"))
        extra = "; ".join(extra)
        if s["state"] in ("dead", "parked") and s["why"]:
            extra = "%s: %s" % (extra, s["why"]) if extra else s["why"]
        lines.append("job %s: %s %s%s%s" % (s["job_id"], s["role"] or "?", s["state"] or "?",
                                            " in %s" % s["cwd"] if s["cwd"] else "",
                                            " (%s)" % extra if extra else ""))
    return _printable(lines)


def text(d):
    """The lines after the existing ones: listener, aux, builders, dropped, controller, autostart, hub, errors."""
    c = d["controller"]
    o = d["outbox"]
    b = d["builders_live"]
    lines = ["listener: %s %s" % (d["listener"]["unit"], d["listener"]["state"])]
    for a in d["aux"]:
        lines.append("aux %s %s: pid %s" % (a["role"] or "?", a["job_id"] or "?",
                                            "none" if a["pid"] is None else
                                            "%d %s" % (a["pid"], "live" if a["alive"] else "gone")))
    lines.append("builders live: %s" % (", ".join(str(p) for p in b) if b else "none"))
    u = d["update"]
    for r in u.get("instances") or []:
        extra = ["controller %s%s" % ((r["controller"] or "unknown")[:12], " (differs)" if u["differs"] else "")]
        extra += ["retry at %s" % r["next_retry"]] if r["next_retry"] else []
        extra += ["notices %s" % " ".join(r["notices"])] if r["notices"] else []
        lines.append("update %s: %s %s %s, %s" % (r["instance"], r["finished_at"] or "?", r["trigger"] or "?",
                                                 r["status"] or "?", ", ".join(extra)))
        lines += ["  " + i for i in r["items"]]
    lines.append("dropped: %d, last: %s" % (o["dropped"], o["dropped_last"]) if o["dropped"] else "dropped: none")
    lines.append("controller: %s (%s) at %s" % (c["head"] or "unknown", c["branch"] or "unknown", c["path"]))
    lines.append(autostart_line(d.get("autostart")))
    h = d["hub"]
    if h is not None:
        if h["ok"]:
            lines.append("hub: %d jobs (%s)" % (len(h["jobs"]), " ".join("%s %s" % (j["id"], j["state"])
                                                                         for j in h["jobs"][:10])))
        else:
            lines.append("hub: unreachable (%s)" % h["error"])
    lines += ["warning: %s" % e for e in d["errors"]]
    return "\n".join(_printable(lines))


def autostart_line(rows):
    if rows is None:
        return "autostart: unknown"
    gaps = autostart.gaps(rows)
    if not gaps:
        return "autostart: ok"
    return "autostart: %d gap%s (%s): run opsctl doctor" % (len(gaps), "" if len(gaps) == 1 else "s", ", ".join(gaps))


def as_json(d):
    return json.dumps(d, indent=1, sort_keys=True, default=str)
