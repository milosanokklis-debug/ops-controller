"""Local outbox: hub calls that must land (report, ask, complete) wait here, oldest first, until they do.

Each entry stores method, path and body only. The ops-hub CLI signs every call when it is sent, so a retry gets a
fresh timestamp and signature (signatures expire after 60 s).
"""
import contextlib
import fcntl
import glob
import json
import os
import re
import time

KEEP_4XX = {401, 408, 429}  # bad proof (often clock skew), timeout, rate limit: retry later, never drop


class Outbox:
    def __init__(self, dir):
        self.dir = dir
        self.dropped = set()  # entry paths dropped by the last flush

    @contextlib.contextmanager
    def _lock(self):
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        with open(os.path.join(self.dir, ".lock"), "w") as h:
            fcntl.flock(h, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(h, fcntl.LOCK_UN)

    def _files(self):
        return sorted(glob.glob(os.path.join(self.dir, "*.json")))

    def put(self, method, path, body):
        """Append an entry. Names carry a sequence number one above the newest entry, so the order does not
        depend on the clock."""
        with self._lock():
            last = 0
            for f in self._files():
                m = re.match(r"^(\d+)", os.path.basename(f))
                last = max(last, int(m.group(1))) if m else last
            name = "%012d.json" % (last + 1)
            tmp = os.path.join(self.dir, "." + name)
            with open(tmp, "w") as f:
                json.dump({"method": method, "path": path, "body": body, "queued_at": time.time()}, f)
            os.replace(tmp, os.path.join(self.dir, name))
            return os.path.join(self.dir, name)

    def entries(self):
        out = []
        for f in self._files():
            try:
                with open(f) as h:
                    out.append(json.load(h))
            except (OSError, ValueError):
                continue
        return out

    def count(self):
        return len(self._files())

    def flush(self, send):
        """Send entries oldest first with send(method, path, body) -> status (raises on network failure).

        2xx: removed. 4xx except 401/408/429: dropped, logged to dropped.log (the hub refused it; retrying cannot
        help). 401/408/429, 5xx or network failure: kept, and the flush stops so later calls never overtake it.
        Returns the number of entries sent. One flush at a time (file lock), so no entry goes out twice.
        """
        with self._lock():
            return self._flush(send)

    def _flush(self, send):
        sent = 0
        self.dropped = set()
        for f in self._files():
            try:
                with open(f) as h:
                    e = json.load(h)
            except (OSError, ValueError):
                self._drop(f, "unreadable entry")
                continue
            try:
                status = send(e.get("method"), e.get("path"), e.get("body"))
            except Exception:
                break
            if 200 <= status < 300:
                os.remove(f)
                sent += 1
            elif 400 <= status < 500 and status not in KEEP_4XX:
                self._drop(f, "%d %s %s" % (status, e.get("method"), e.get("path")))
                self.dropped.add(f)
            else:
                break
        return sent

    def _drop(self, f, why):
        with open(os.path.join(self.dir, "dropped.log"), "a") as h:
            h.write("%s %s %s\n" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), os.path.basename(f), why))
        try:
            os.remove(f)
        except OSError:
            pass
