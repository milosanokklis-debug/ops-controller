"""Local outbox: hub calls that must land (report, ask, complete) wait here, oldest first, until they do.

Each entry stores method, path and body only. The ops-hub CLI signs every call when it is sent, so a retry gets a
fresh timestamp and signature (signatures expire after 60 s).
"""
import glob
import itertools
import json
import os
import time

_seq = itertools.count()


class Outbox:
    def __init__(self, dir):
        self.dir = dir

    def _files(self):
        return sorted(glob.glob(os.path.join(self.dir, "*.json")))

    def put(self, method, path, body):
        os.makedirs(self.dir, mode=0o700, exist_ok=True)
        name = "%020d-%06d-%d.json" % (time.time_ns(), next(_seq) % 1000000, os.getpid())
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

        2xx: removed. 4xx: dropped, logged to dropped.log (the hub refused it; retrying cannot help).
        5xx or network failure: kept, and the flush stops so later calls never overtake it. Returns entries sent.
        """
        sent = 0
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
            elif 400 <= status < 500:
                self._drop(f, "%d %s %s" % (status, e.get("method"), e.get("path")))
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
