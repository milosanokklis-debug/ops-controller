"""How close this device's Claude account is to its usage limit, from what Claude Code reports locally.

No API call is made. Three sources, kept in <state dir>/usage.json:
- stream: the rate_limit_event lines claude -p prints with --output-format stream-json --verbose (opsctl's own runs
  write them to <state dir>/logs). rate_limit_info.unifiedWindows.{five_hour,seven_day} carry utilization (0-1,
  may pass 1), resetsAt (Unix seconds) and status (allowed, allowed_warning, rejected).
- statusline: the JSON Claude Code pipes to a statusLine command, recorded with `opsctl usage record`
  (rate_limits.{five_hour,seven_day}.{used_percentage 0-100, resets_at}).
- hit and forced: a run that ended on a usage-limit message (limit_hit), and `opsctl usage near|ok` by hand.

A window counts as near the limit while its reset time is ahead and it is at or over the threshold, or rejected.
The reading stays near until the latest reset of the tripped windows. Data that is missing never makes a near
reading ok; only a newer reading of the same source, the reset time, or `opsctl usage ok` does.
"""
import contextlib
import datetime
import fcntl
import glob
import json
import os
import re
import tempfile
import time
import zoneinfo

FILE = "usage.json"
WINDOWS = ("five_hour", "seven_day")
LABEL = {"five_hour": "5-hour", "seven_day": "weekly"}
HIT_TTL = 3600  # a limit message with no reset time pauses claims this long
RESUME_AFTER = 120  # a run paused on the limit continues this long after the reset
TAIL = 2 * 1024 * 1024  # only the end of a log is read: the latest event and the result are there


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def utc(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def windows_from_event(info):
    """{window: {pct, resets_at, status}} from a rate_limit_info object."""
    out = {}
    if not isinstance(info, dict):
        return out
    uw = info.get("unifiedWindows")
    for w in WINDOWS:
        x = uw.get(w) if isinstance(uw, dict) else None
        if isinstance(x, dict) and _num(x.get("resetsAt")):
            out[w] = {"pct": x["utilization"] * 100 if _num(x.get("utilization")) else None,
                      "resets_at": int(x["resetsAt"]), "status": x.get("status")}
    w = info.get("rateLimitType")
    if info.get("status") == "rejected" and w in WINDOWS and _num(info.get("resetsAt")):
        out.setdefault(w, {"pct": None, "resets_at": int(info["resetsAt"])})["status"] = "rejected"
    return out


def windows_from_statusline(data):
    out = {}
    rl = data.get("rate_limits") if isinstance(data, dict) else None
    for w in WINDOWS:
        x = rl.get(w) if isinstance(rl, dict) else None
        if isinstance(x, dict) and _num(x.get("resets_at")) and _num(x.get("used_percentage")):
            out[w] = {"pct": float(x["used_percentage"]), "resets_at": int(x["resets_at"]), "status": None}
    return out


def _tail_lines(path):
    """The lines of the last TAIL bytes of a log, the first (maybe cut) one dropped. Raises OSError."""
    with open(path, "rb") as fb:
        fb.seek(0, os.SEEK_END)
        size = fb.tell()
        fb.seek(max(0, size - TAIL))
        lines = fb.read().decode("utf-8", errors="replace").splitlines()
    return lines[1:] if size > TAIL and lines else lines


def read_stream(path):
    """(last rate_limit_info, last result object) in a claude stream-json log; (None, None) for neither."""
    info = result = None
    try:
        for line in _tail_lines(path):
            line = line.strip()
            # only these two kinds matter, so the (large) verbose lines are never parsed
            if not line.startswith("{") or ('"rate_limit_event"' not in line and '"result"' not in line):
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if not isinstance(d, dict):
                continue
            if d.get("type") == "rate_limit_event" and isinstance(d.get("rate_limit_info"), dict):
                info = d["rate_limit_info"]
            elif d.get("type") == "result":
                result = d
    except OSError:
        pass
    return info, result


LIMIT_TEXT = re.compile(r"\b(usage|session|5-hour|weekly|opus|sonnet)\s+limit\s+(reached|hit)\b|\bhit your (usage )?limit\b",
                        re.I)
RESET_EPOCH = re.compile(r"\|\s*(\d{9,})")
RESET_AT = re.compile(r"resets\s+(\d{1,2})(?::(\d{2}))?\s*([ap]m)(?:\s*\(([^)]+)\))?", re.I)


def _next_at(now, hour, minute, zone):
    """The next hour:minute after now, in zone (an IANA name) or else local time."""
    tz = None
    if zone:
        try:
            tz = zoneinfo.ZoneInfo(zone.strip())
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            tz = None
    base = datetime.datetime.fromtimestamp(now, tz)
    for day in (0, 1):
        t = (base + datetime.timedelta(days=day)).replace(hour=hour, minute=minute, second=0, microsecond=0)
        if t.timestamp() > now:
            return int(t.timestamp())
    return None


def _text_reset(text, now):
    m = RESET_EPOCH.search(text)
    if m:
        return int(m.group(1))
    m = RESET_AT.search(text)
    if not m:
        return None
    hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "pm" else 0)
    minute = int(m.group(2) or 0)
    return _next_at(now, hour, minute, m.group(4)) if hour < 24 and minute < 60 else None


def _error_text(d):
    """The text of an error result or of Claude Code's own (synthetic) error message; None for anything else."""
    if d.get("type") == "result":
        return str(d.get("result") or "") if d.get("is_error") else None
    msg = d.get("message") if isinstance(d.get("message"), dict) else {}
    if d.get("type") != "assistant" or not (d.get("error") or msg.get("model") == "<synthetic>"):
        return None
    return " ".join(str(c.get("text") or "") for c in msg.get("content") or [] if isinstance(c, dict))


def resume_at(reset, now):
    """When a run stopped on the limit continues: RESUME_AFTER past the reset, or past HIT_TTL from now."""
    return int(reset if _num(reset) and reset > now else now + HIT_TTL) + RESUME_AFTER


def limit_hit(path, now):
    """(True, reset epoch or None) when the claude stream-json log at path ends on the usage or session limit, else
    (False, None). A hit is a last rate_limit_event that was rejected (its resetsAt wins), or an error result or
    error message (the last one) whose text says the limit was reached or hit (the reset from "|<epoch>" or "resets 3pm (Zone)")."""
    info, texts = None, []
    try:
        lines = _tail_lines(path)
    except OSError:
        return False, None
    for line in lines:
        line = line.strip()
        if not line.startswith("{") or not ('"rate_limit_event"' in line or '"result"' in line
                                            or ('"assistant"' in line and "limit" in line.lower())):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict):
            continue
        if d.get("type") == "rate_limit_event" and isinstance(d.get("rate_limit_info"), dict):
            info = d["rate_limit_info"]
        else:
            t = _error_text(d)
            if t:
                texts.append(t)
    if isinstance(info, dict) and info.get("status") == "rejected":
        if _num(info.get("resetsAt")):
            return True, int(info["resetsAt"])
        rejected = [x["resets_at"] for x in windows_from_event(info).values() if x.get("status") == "rejected"]
        return True, max(rejected) if rejected else None
    if texts and LIMIT_TEXT.search(texts[-1]):
        return True, _text_reset(texts[-1], now)
    return False, None


LOGIN_CODE = re.compile(r"\b(authentication_failed|login_expired)\b")


def login_hit(path):
    """True when the claude stream-json log at path ends on Claude Code's own error that its login failed or expired.
    Tool output and the agent's text never count, nor does an error the run went on after. The closing result line
    repeats the text of the error line before it, without its code."""
    try:
        lines = _tail_lines(path)
    except OSError:
        return False
    closing = None
    for line in reversed(lines):
        line = line.strip()
        if not line.startswith("{") or ('"assistant"' not in line and '"result"' not in line):
            continue
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("type") not in ("assistant", "result"):
            continue
        text = _error_text(d)
        if text is None or (closing and text != closing):
            return False
        if LOGIN_CODE.search(str(d.get("error"))) or "failed to authenticate" in text.lower():
            return True
        if d["type"] == "assistant" or d.get("error"):
            return False
        closing = text
    return False


class Usage:
    def __init__(self, state_dir, logs_dir=None):
        self.path = os.path.join(state_dir, FILE)
        self.logs_dir = logs_dir

    # ---- file
    @contextlib.contextmanager
    def _locked(self):
        d = os.path.dirname(self.path)
        os.makedirs(d, mode=0o700, exist_ok=True)
        with open(os.path.join(d, ".usage.lock"), "w") as h:
            fcntl.flock(h, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(h, fcntl.LOCK_UN)

    def _load(self):
        """The stored readings, {} when there are none, None when the file cannot be read."""
        try:
            with open(self.path) as f:
                d = json.load(f)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            return None
        return d if isinstance(d, dict) else None

    def _update(self, fn, replace_bad=True):
        """Change the file under the lock. An unreadable file is replaced only by a reading someone gave on
        purpose (a hit, `usage near|ok`, a statusline), never by a scan, so a scan cannot erase a near reading."""
        with self._locked():
            d = self._load()
            if d is None:
                if not replace_bad:
                    return
                d = {}
            fn(d)
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(self.path), prefix=".usage-")
            try:
                with os.fdopen(fd, "w") as f:
                    json.dump(d, f, indent=1, sort_keys=True)
                os.replace(tmp, self.path)
            finally:
                if os.path.exists(tmp):
                    os.remove(tmp)

    # ---- sources
    def scan(self, now):
        """Read rate_limit_event lines from logs changed since the last scan; the newest log with one wins."""
        if not self.logs_dir or not os.path.isdir(self.logs_dir):
            return
        d = self._load() or {}
        since = d.get("scanned_mtime") if _num(d.get("scanned_mtime")) else 0
        files = []
        for p in glob.glob(os.path.join(self.logs_dir, "*.json")):
            try:
                m = os.path.getmtime(p)
            except OSError:
                continue
            if m > since:
                files.append((m, p))
        if not files:
            return
        found = None
        for m, p in sorted(files, reverse=True):
            info, _ = read_stream(p)
            ws = windows_from_event(info)
            if ws:
                found = (m, ws)
                break
        top = max(m for m, _ in files)

        def apply(d):
            d["scanned_mtime"] = max(top, d.get("scanned_mtime") or 0)
            old = d.get("stream") if isinstance(d.get("stream"), dict) else {}
            cleared = d.get("cleared_at") if _num(d.get("cleared_at")) else 0
            if found and found[0] >= (old.get("at") or 0) and found[0] > cleared:
                d["stream"] = {"at": found[0], "windows": found[1]}
        self._update(apply, replace_bad=False)

    def record_statusline(self, data, now):
        ws = windows_from_statusline(data)
        if ws:
            self._update(lambda d: d.__setitem__("statusline", {"at": now, "windows": ws}))
        return ws

    def record_hit(self, until, now):
        until = until if _num(until) and until > now else now + HIT_TTL
        self._update(lambda d: d.__setitem__("hit", {"at": now, "until": int(until)}))

    def force_near(self, now, minutes=60):
        self._update(lambda d: d.__setitem__("forced", {"at": now, "until": int(now + minutes * 60)}))

    def clear(self, now):
        """`opsctl usage ok`: drop every stored reading; older logs are not read again."""
        def apply(d):
            for k in ("stream", "statusline", "hit", "forced"):
                d.pop(k, None)
            d["cleared_at"] = now
        self._update(apply)

    # ---- reading
    def current(self, now, threshold=90):
        """{state: near_limit|ok, until, why}; None when the file cannot be read (the caller keeps what it had)."""
        d = self._load()
        if d is None:
            return None
        near = []  # (until, why)
        f = d.get("forced")
        if isinstance(f, dict) and _num(f.get("until")) and f["until"] > now:
            near.append((f["until"], "forced by hand (opsctl usage near)"))
        h = d.get("hit")
        if isinstance(h, dict) and _num(h.get("until")) and h["until"] > now:
            near.append((h["until"], "a run stopped on the usage limit"))
        for src in ("stream", "statusline"):
            r = d.get(src)
            ws = r.get("windows") if isinstance(r, dict) else None
            for w, x in (ws or {}).items():
                if not isinstance(x, dict) or not _num(x.get("resets_at")) or x["resets_at"] <= now:
                    continue
                pct = x.get("pct")
                if x.get("status") == "rejected" or (_num(pct) and pct >= threshold):
                    shown = "rejected" if not _num(pct) else "%d%%" % round(pct)
                    near.append((x["resets_at"], "%s window %s (threshold %d%%, %s)" % (LABEL.get(w, w), shown,
                                                                                    threshold, src)))
        if not near:
            return {"state": "ok", "until": None, "why": None}
        until = max(u for u, _ in near)
        return {"state": "near_limit", "until": int(until), "why": "; ".join(w for _, w in near)}

    def weekly(self, now):
        """{pct, resets_at} of the newest stored seven_day reading whose reset is ahead; None when there is none."""
        d, best = self._load() or {}, None
        for src in ("stream", "statusline"):
            r = d.get(src)
            ws = r.get("windows") if isinstance(r, dict) else None
            x = ws.get("seven_day") if isinstance(ws, dict) else None
            if (isinstance(x, dict) and _num(x.get("pct")) and _num(x.get("resets_at")) and x["resets_at"] > now
                    and (best is None or (r.get("at") or 0) > best[0])):
                best = (r.get("at") or 0, {"pct": x["pct"], "resets_at": x["resets_at"]})
        return best[1] if best else None


def summary(windows):
    parts = ["%s %d%%" % ({"five_hour": "5h", "seven_day": "7d"}[w], round(windows[w]["pct"]))
             for w in WINDOWS if w in windows and _num(windows[w].get("pct"))]
    return "usage " + (" · ".join(parts) if parts else "unknown")
