"""A job's attachments (screenshots the owner put in the website chat), fetched from the website into
$STATE/attachments/<job id>/ before an agent starts, and again on `opsctl job attachments`.

The website answers behind Cloudflare Access: a service token (client id and secret, kept in the user's keyring by
`opsctl planner-token set`) goes in two headers, never in argv or a log. Redirects are never followed (Access sends a
bad token to a login page): any 3xx, 401 or 403 means "not available". One short attempt, no retry here.
"""
import hashlib
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import time

from opsctl.hub import HubError

SERVICE = "opsctl"
ID_ACCOUNT, SECRET_ACCOUNT = "planner-access-client-id", "planner-access-client-secret"
TIMEOUT = 5          # seconds for the whole fetch of one job
MAX_FILES, MAX_BYTES = 20, 25 * 1024 * 1024
FOOTER = re.compile(r"^Attachments \(the listener saves them under \$OPSCTL_ATTACHMENTS\):", re.M)
SOFT = "attachments not available yet: run `opsctl job attachments`"
_HEX32, _HEX64 = re.compile(r"^[0-9a-f]{32}$"), re.compile(r"^[0-9a-f]{64}$")


def planner_url(env, conf):
    u = (env.get("OPS_PLANNER_URL") or (conf or {}).get("planner_url") or "").rstrip("/")
    ok = u.startswith("https://") or u.startswith("http://127.0.0.1")  # the secret goes with every request
    return u if ok else ""


def creds(env, run=subprocess.run):
    """(client id, client secret) from the keyring, or None. 5 s each: a locked keyring must not hang a tick."""
    if env.get("OPSCTL_KEYCHAIN") == "off":
        return None
    out = []
    for account in (ID_ACCOUNT, SECRET_ACCOUNT):
        try:
            p = run(["secret-tool", "lookup", "service", SERVICE, "account", account], stdin=subprocess.DEVNULL,
                    capture_output=True, text=True, timeout=TIMEOUT)
        except (OSError, subprocess.SubprocessError):
            return None
        v = (p.stdout or "").strip()
        if p.returncode != 0 or not v or "\n" in v:
            return None
        out.append(v)
    return tuple(out)


def store_creds(client_id, secret, run=subprocess.run):
    """secret-tool store, the value on its stdin (never argv). Returns an error text or None."""
    for account, v in ((ID_ACCOUNT, client_id), (SECRET_ACCOUNT, secret)):
        try:
            p = run(["secret-tool", "store", "--label=opsctl planner access", "service", SERVICE, "account", account],
                    input=v, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError) as e:
            return "secret-tool: %s" % e
        if p.returncode != 0:
            return "secret-tool store failed for %s" % account
    return None


def clean_name(name):
    n = "".join(c for c in str(name or "") if ord(c) >= 32 and c != "\x7f")
    n = n.replace("/", "").replace("\\", "").replace("..", "").strip().lstrip(".").strip()
    return n[:150] or "file"


def _unique(name, used):
    stem, ext = os.path.splitext(name)
    out, i = name, 1
    while out in used:
        i += 1
        out = "%s (%d)%s" % (stem, i, ext)
    used.add(out)
    return out


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_open = urllib.request.build_opener(_NoRedirect).open


def _get(url, auth, deadline, limit):
    req = urllib.request.Request(url, headers={"CF-Access-Client-Id": auth[0], "CF-Access-Client-Secret": auth[1]})
    left = deadline - time.monotonic()
    if left <= 0:
        raise OSError("timed out")
    with _open(req, timeout=left) as r:
        if r.status != 200:
            raise OSError("HTTP %s" % r.status)
        data = r.read(limit + 1)
    if len(data) > limit:
        raise OSError("too large")
    return data


def fetch(base, job_id, folder, auth, lane):
    """Save the job's missing files into folder. Returns (paths of every file now there, error text or None)."""
    return _fetch(base, "/api/ops/job-attachments", {"job": job_id, "lane": lane}, folder, auth)


def fetch_console(base, lane, seq, folder, auth):
    """Save the files of the lane console's owner message seq into folder: (paths, error text or None)."""
    return _fetch(base, "/api/ops/console-attachments", {"lane": lane, "seq": seq}, folder, auth)


def _fetch(base, route, query, folder, auth):
    """The website's list at route?query, then each file at route/<id>?query (sha256-checked, 0600, .part then rename)."""
    deadline = time.monotonic() + TIMEOUT
    q = urllib.parse.urlencode(query)
    try:
        items = json.loads(_get("%s%s?%s" % (base, route, q), auth, deadline, 1 << 20))
    except (OSError, ValueError, urllib.error.URLError) as e:  # HTTPError is an OSError: 3xx, 401, 403, 5xx
        return [], "website: %s" % e
    if not isinstance(items, list):
        return [], "website: unexpected answer"
    paths, used = [], set()
    for it in items[:MAX_FILES]:
        if not isinstance(it, dict) or not _HEX32.match(str(it.get("id"))) or not _HEX64.match(str(it.get("sha256"))):
            continue
        size = it.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or not 0 <= size <= MAX_BYTES:
            continue
        dest = os.path.join(folder, _unique(clean_name(it.get("name")), used))
        try:
            if os.path.isfile(dest):
                with open(dest, "rb") as f:
                    if _sha(f.read()) == it["sha256"]:
                        paths.append(dest)
                        continue
            data = _get("%s%s/%s?%s" % (base, route, it["id"], q), auth, deadline, size)
            if len(data) != size or _sha(data) != it["sha256"]:
                continue  # a mismatch is dropped, nothing written
            tmp = dest + ".part"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, dest)
            paths.append(dest)
        except (OSError, urllib.error.URLError):
            continue
    return paths, None


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def site(env, conf, run=subprocess.run):
    """(website url, auth, None) when configured, else (None, None, what is missing)."""
    base = planner_url(env, conf)
    if not base:
        return None, None, "no planner_url (settings) or OPS_PLANNER_URL"
    auth = creds(env, run)
    if not auth:
        return None, None, "no planner access token in the keyring (opsctl planner-token set)"
    return base, auth, None


def run_fetch(job_id, folder, env, conf, run=subprocess.run):
    """Configured fetch for one job, asking as this device's lane: (paths, error text or None)."""
    lane = (conf or {}).get("lane")
    if not lane:
        return [], "no lane in the settings"
    base, auth, err = site(env, conf, run)
    return fetch(base, job_id, folder, auth, lane) if base else ([], err)


def run_console_fetch(lane, seq, folder, env, conf, run=subprocess.run):
    """Configured fetch of one console owner message's files: (paths, error text or None)."""
    base, auth, err = site(env, conf, run)
    return fetch_console(base, lane, seq, folder, auth) if base else ([], err)


def make_folder(state_dir, job_id):
    d = os.path.join(state_dir, "attachments", job_id)
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


class Fetcher:
    """The Preparer's hook: try once, and say so on the job when a footer promised files."""

    def __init__(self, env, conf, hub=None, log=lambda s: None, run=subprocess.run):
        self.env, self.conf, self.hub, self.log, self.run = env, conf, hub, log, run

    def __call__(self, job, folder):
        jid = str(job["id"])
        footer = bool(FOOTER.search(str(job.get("prompt") or "")))
        configured = bool(planner_url(self.env, self.conf))
        paths, err = ([], None)
        if configured:
            try:
                paths, err = run_fetch(jid, folder, self.env, self.conf, self.run)
            except Exception as e:  # never fail a launch over attachments
                err = "fetch failed: %r" % e
        if footer and not paths:
            self.log("job %s: attachments: %s" % (jid, err or "none yet"))
            if self.hub is not None:
                try:
                    self.hub.progress(jid, SOFT)
                except HubError as e:
                    self.log("job %s: progress not posted: %s" % (jid, e))


def command(env, out, run=subprocess.run):
    """`opsctl job attachments`: refetch into $OPSCTL_ATTACHMENTS and print the paths."""
    from opsctl import config, settings
    jid = env["OPSCTL_JOB_ID"]
    folder = env.get("OPSCTL_ATTACHMENTS") or os.path.join(config.state_dir(env), "attachments", jid)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    try:
        conf = settings.load(env)
    except settings.SettingsError:
        conf = {}
    paths, err = run_fetch(jid, folder, env, conf, run)
    if err and not os.listdir(folder):
        out.write("attachments not available: %s\n" % err)
        return 1
    paths = sorted(os.path.join(folder, f) for f in os.listdir(folder) if not f.endswith(".part"))
    out.write("\n".join(paths) + "\n" if paths else "no attachments for this job\n")
    return 0
