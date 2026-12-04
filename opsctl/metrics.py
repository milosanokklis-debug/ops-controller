"""PC metrics for the heartbeat (contract v3.41 `metrics`): cpu, mem and swap use in percent, free disk and the
1-minute load. Linux /proc only; a value that cannot be read is left out, and with nothing read from /proc there are
no metrics at all."""
import os


def _read(path):
    with open(path) as f:
        return f.read()


def _cpu(text):
    """(busy, total) jiffies from /proc/stat's first line; idle counts idle and iowait."""
    v = [int(x) for x in text.split("\n", 1)[0].split()[1:9]]
    return sum(v) - v[3] - v[4], sum(v)


def _pct(part, whole):
    return round(min(100.0, max(0.0, 100.0 * part / whole)), 1) if whole > 0 else 0.0


def sample(prev, disk_free=None):
    """(metrics, cpu sample): cpu_pct is the use since prev (the last call's cpu sample; None: since boot)."""
    out, cur = {}, None
    try:
        cur = _cpu(_read("/proc/stat"))
        p = prev or (0, 0)
        out["cpu_pct"] = _pct(cur[0] - p[0], cur[1] - p[1])
    except (OSError, ValueError, IndexError):
        pass
    try:
        m = {k: int(v.split()[0]) for k, v in (ln.split(":", 1) for ln in _read("/proc/meminfo").splitlines() if ":" in ln)}
        out["mem_pct"] = _pct(m["MemTotal"] - m["MemAvailable"], m["MemTotal"])
        out["swap_pct"] = _pct(m["SwapTotal"] - m["SwapFree"], m["SwapTotal"])
    except (OSError, ValueError, IndexError, KeyError):
        pass
    try:
        out["load1"] = round(max(0.0, os.getloadavg()[0]), 1)
    except OSError:
        pass
    if out and disk_free is not None:  # nothing read from /proc: no metrics at all
        out["disk_free_gb"] = disk_free
    return out, cur
