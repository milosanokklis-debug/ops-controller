"""A job's attachments (screenshots the owner put in the website chat), fetched from the website into
$STATE/attachments/<job id>/ before an agent starts, and again on `opsctl job attachments`.

The website answers behind Cloudflare Access: a service token (client id and secret, kept in the user's keyring by
`opsctl planner-token set`) goes in two headers, never in argv or a log. Redirects are never followed (Access sends a
bad token to a login page): any 3xx, 401 or 403 means "not available". One short attempt, no retry here.

The other way, `opsctl console attach` and `opsctl job attach` send an agent's images to the website for the owner.
"""
import hashlib
import http.client
import json
import os
import re
import secrets
import stat
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import time

from opsctl import settings
from opsctl.hub import HubError

SERVICE = "opsctl"
ROW = "planner-access"  # the connection name of the website's access token
ID_ACCOUNT, SECRET_ACCOUNT = "planner-access-client-id", "planner-access-client-secret"
TIMEOUT = 5          # seconds for the whole fetch of one job
MAX_FILES, MAX_BYTES = 20, 25 * 1024 * 1024
UPLOAD_TIMEOUT = 30
CONFIRM_TRIES, RETRY_WAIT = 3, 2
MAX_CAPTION = 300
MAX_IMAGES, MAX_IMAGE_BYTES = 10, 5 * 1024 * 1024
_IMAGE = re.compile(rb"\x89PNG\r\n\x1a\n|\xff\xd8\xff|RIFF....WEBP", re.S)
SECRET_DIRS = {".config", ".ssh", ".gnupg", ".aws", "keyrings", "opsctl-browser"}
FOOTER = re.compile(r"^Attachments \(the listener saves them under \$OPSCTL_ATTACHMENTS\):", re.M)
SOFT = "attachments not available yet: run `opsctl job attachments`"
_HEX32, _HEX64 = re.compile(r"^[0-9a-f]{32}$"), re.compile(r"^[0-9a-f]{64}$")


def planner_url(env, conf):
    u = (env.get("OPS_PLANNER_URL") or (conf or {}).get("planner_url") or "").rstrip("/")
    return u if settings.planner_url_ok(u) else ""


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


def access_site(env, conf):
    """The website's address when this device keeps its access token in the keyring, else ""."""
    return "" if env.get("OPSCTL_KEYCHAIN") == "off" else planner_url(env, conf)


def access_state(base, auth):
    """(state, why) of the website's access token, for the connections list. Any answer of the website's own is a pass."""
    if not auth:
        return "expired", "needs the website's access token"
    try:
        with _open(_request(base + "/api/ops/job-attachments", auth), timeout=TIMEOUT):
            return "connected", None
    except urllib.error.HTTPError as e:
        e.close()
        if 300 <= e.code < 400 or e.code in (401, 403):
            return "expired", "the website refused the token"
        return ("connected", None) if e.code < 500 else ("failing", "the website answered %d" % e.code)
    except ValueError:  # its text holds the token
        return "expired", "the stored token holds a character no token has"
    except (OSError, http.client.HTTPException) as e:
        return "failing", "the website did not answer: %s" % getattr(e, "reason", e)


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


def _request(url, auth):
    return urllib.request.Request(url, headers={"CF-Access-Client-Id": auth[0], "CF-Access-Client-Secret": auth[1]})


def _get(url, auth, deadline, limit):
    left = deadline - time.monotonic()
    if left <= 0:
        raise OSError("timed out")
    with _open(_request(url, auth), timeout=left) as r:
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


class AttachError(Exception):
    """Why an image was not sent: one line, never a token."""


def read_images(paths, env=os.environ):
    """[(name, bytes)] of an agent's images, or AttachError. The path rules look at the opened file, which is the one
    read, so a link or a later swap cannot lead elsewhere."""
    if len(paths) > MAX_IMAGES:
        raise AttachError("at most %d images per command, got %d" % (MAX_IMAGES, len(paths)))
    from opsctl import browser
    profiles = [os.path.realpath(p) for p in browser.deny_paths(env)]
    names = [clean_name(_printable(os.path.basename(p))) for p in paths]
    return [(name, _read_image(name, p, profiles)) for name, p in zip(names, paths)]


def _read_image(name, path, profiles):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        try:
            if any(_secret_place(p, profiles) for p in (os.path.abspath(path), os.readlink("/proc/self/fd/%d" % fd))):
                raise AttachError("%s: refused, it is in a secret location or has a secret's name" % name)
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise AttachError("%s: not a regular file" % name)
            with os.fdopen(fd, "rb", closefd=False) as f:
                data = f.read(MAX_IMAGE_BYTES + 1)
        finally:
            os.close(fd)
    except OSError as e:
        raise AttachError("%s: %s" % (name, e.strerror))
    if len(data) > MAX_IMAGE_BYTES:
        raise AttachError("%s: larger than 5 MB" % name)
    if not _IMAGE.match(data):
        raise AttachError("%s: not a PNG, JPEG or WebP image" % name)
    return data


def _secret_place(real, profiles):
    from opsctl.jobcli import _protected
    parts = real.lower().split("/")
    return (_protected(real) or any(p in SECRET_DIRS or p.startswith(".env") for p in parts)
            or any(real == d or real.startswith(d + os.sep) for d in profiles))


REFUSALS = {404: "the website knows no such chat in this lane", 405: "the website needs an update",
            413: "the website says it is larger than 5 MB", 415: "the website says it is not a PNG, JPEG or WebP image",
            429: "the daily image limit of this chat is reached"}


def _send(method, base, route, query, auth, body, content_type):
    """The website's JSON answer, or AttachError."""
    req = urllib.request.Request("%s%s?%s" % (base, route, urllib.parse.urlencode(query)), data=body, method=method,
                                 headers={"CF-Access-Client-Id": auth[0], "CF-Access-Client-Secret": auth[1],
                                          "Content-Type": content_type})
    try:
        with _open(req, timeout=UPLOAD_TIMEOUT) as r:
            return json.loads(r.read(1 << 16))
    except urllib.error.HTTPError as e:
        e.close()
        refused = e.code < 400 or e.code in (401, 403)
        raise AttachError("the website refused the access token (HTTP %d)" % e.code if refused
                          else REFUSALS.get(e.code, "the website answered HTTP %d" % e.code))
    except (OSError, http.client.HTTPException) as e:
        raise AttachError("website: %s" % getattr(e, "reason", e))
    except ValueError:
        raise AttachError("website: unexpected answer")


def upload_image(base, route, query, auth, name, data, caption):
    """Store one image for the chat that route and query name; its id."""
    mark = secrets.token_hex(16)
    fields = [('name="file"; filename="%s"\r\nContent-Type: application/octet-stream' % name.replace('"', ""), data)]
    if caption:
        fields.append(('name="caption"', caption.encode("utf-8", "replace")))
    part = b"--%s\r\nContent-Disposition: form-data; %s\r\n\r\n%s\r\n"
    body = b"".join(part % (mark.encode(), head.encode("utf-8", "replace"), value) for head, value in fields)
    body += b"--%s--\r\n" % mark.encode()
    answer = _send("POST", base, route, query, auth, body, "multipart/form-data; boundary=" + mark)
    image = answer.get("id") if isinstance(answer, dict) else None
    if not isinstance(image, str) or not _HEX32.fullmatch(image):
        raise AttachError("website: unexpected answer")
    return image


def confirm_images(base, route, query, auth, ids):
    """Tell the website the chat has the message that names these images, so it keeps them."""
    _send("PUT", base, route, query, auth, json.dumps({"ids": ids}).encode(), "application/json")


def _printable(text):
    return "".join(c for c in text if c.isprintable())


def clean_caption(text):
    return _printable(" ".join((text or "").split())).strip()


def upload_images(images, route, query, env):
    """Store [(name, bytes, caption)] on the website. (ids, confirm): call confirm() once the hub has the text that names
    them; it returns None, or the AttachError of the last try."""
    base, auth, missing = site(env, load_conf(env))
    if missing:
        raise AttachError(missing)
    ids = [upload_image(base, route, query, auth, *image) for image in images]

    def confirm():
        for n in range(CONFIRM_TRIES):
            try:
                return confirm_images(base, route, query, auth, ids)
            except AttachError as e:
                err = e
            if n + 1 < CONFIRM_TRIES:
                time.sleep(RETRY_WAIT)
        return err
    return ids, confirm


def attach(paths, caption, route, query, post, env, out):
    """Store the images on the website, post(text) one hub text that names them, then confirm them. The exit code."""
    caption = clean_caption(caption)
    try:
        if len(caption.encode("utf-16-le")) // 2 > MAX_CAPTION:
            raise AttachError("the caption is longer than %d characters" % MAX_CAPTION)
        images = read_images(paths, env)
        ids, confirm = upload_images([(name, data, caption) for name, data in images], route, query, env)
        intro = caption or "Image: " + ", ".join(name for name, _ in images)
        post("\n".join([intro] + ["[image:%s]" % i for i in ids]))
    except (AttachError, HubError) as e:
        out.write("images not attached: %s. Your text reply is not affected.\n" % e)
        return 1
    err = confirm()
    if err is None:
        out.write("%d image%s attached\n" % (len(ids), "s" if len(ids) > 1 else ""))
        return 0
    out.write("images posted but not confirmed: %s. The website drops them after a day; do not attach them again now. "
              "Your text reply is not affected.\n" % err)
    return 1


def load_conf(env):
    try:
        return settings.load(env)
    except settings.SettingsError:
        return {}


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def site(env, conf, run=subprocess.run):
    """(website url, auth, None) when configured, else (None, None, what is missing)."""
    base = planner_url(env, conf)
    if not base:
        return None, None, "no planner_url (settings) or OPS_PLANNER_URL"
    auth = creds(env, run)
    if not auth:
        return None, None, ("no planner access token in the keyring (an agent asks for it: "
                            "opsctl job owner-action credential --name %s --why ...)" % ROW)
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
    from opsctl import config
    jid = env["OPSCTL_JOB_ID"]
    folder = env.get("OPSCTL_ATTACHMENTS") or os.path.join(config.state_dir(env), "attachments", jid)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    paths, err = run_fetch(jid, folder, env, load_conf(env), run)
    if err and not os.listdir(folder):
        out.write("attachments not available: %s\n" % err)
        return 1
    paths = sorted(os.path.join(folder, f) for f in os.listdir(folder) if not f.endswith(".part"))
    out.write("\n".join(paths) + "\n" if paths else "no attachments for this job\n")
    return 0
