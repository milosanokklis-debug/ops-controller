"""`opsctl ui-lib capture` and `root`: one page at a time through skills/ui-stages/tools/capture.mjs, into the shared
root when this user may write it, else the private one. A run that stops halfway goes on where it was."""
import contextlib
import datetime
import fcntl
import json
import os
import shutil
import subprocess

from opsctl import config
from opsctl.uilib import store

TOOL = os.path.join(config.HERE, "skills", "ui-stages", "tools", "capture.mjs")
MAX_BYTES = 3 * 1024 ** 3
MIN_FREE = 15 * 1024 ** 3
ENTRY_BYTES = 1536 * 1024
TRIES = 2
RC_FULL = 3


def capture_page(url, folder):
    """Run capture.mjs: (status, reason). Raises LibraryError when the tool itself fails."""
    env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "CHROME_BIN", "LANG") if k in os.environ}
    try:
        p = subprocess.run(["node", TOOL, url, folder], env=env, capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise store.LibraryError("capture.mjs did not run: %s" % e)
    if p.returncode == 2:
        return "blocked", "not a public web address"
    if p.returncode not in (0, 3):
        raise store.LibraryError(p.stderr.strip()[:300] or "capture.mjs exit %d" % p.returncode)
    result = json.loads(p.stdout)
    return result["status"], result.get("reason")


def tree_size(folder):
    total = 0
    for d, _, files in os.walk(folder):
        for name in files:
            with contextlib.suppress(FileNotFoundError):  # a running capture renames its folder
                total += os.path.getsize(os.path.join(d, name))
    return total


def no_room(st, root):
    used, free = sum(map(tree_size, st.roots())), shutil.disk_usage(root).free
    if used + ENTRY_BYTES > MAX_BYTES:
        return "the library is full: %s of %s" % (size(used), size(MAX_BYTES))
    if free < MIN_FREE:
        return "only %s free on the disk, the library keeps %s free" % (size(free), size(MIN_FREE))
    return None


def size(n):
    return "%.1f GB" % (n / 1024 ** 3) if n >= 1024 ** 3 else "%.1f MB" % (n / 1024 ** 2)


@contextlib.contextmanager
def locked(st):
    st.make_private()
    with open(os.path.join(st.private, "capture.lock"), "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise store.LibraryError("another capture is running; try again when it is done")
        yield


def run(st, ids, limit, retry, capture_page, say):
    todo = st.named(ids) if ids else [e for e in st.entries() if e["kind"] in store.IMAGE_KINDS]
    with locked(st):
        tries_path = os.path.join(st.private, "tries.json")
        tries = store.read_json(tries_path, {})
        todo = [e for e in {e["id"]: e for e in todo}.values() if not st.media_dir(e)]
        given_up = [] if retry else [e for e in todo if tries.get(e["id"], {}).get("tries", 0) >= TRIES]
        for e in given_up:
            say("%s: skipped after %d tries (%s); try again with --retry" % (e["id"], TRIES, tries[e["id"]]["reason"]))
        todo = [e for e in todo if e not in given_up]
        failed = 0
        for e in todo[:limit]:
            root = st.write_root()
            full = no_room(st, root)
            if full:
                say("stopped: %s" % full)
                return RC_FULL
            with st.new_folder(root, os.path.join("captures", e["id"])) as folder:
                try:
                    status, reason = capture_page(e["url"], folder)
                except store.LibraryError as err:
                    status, reason = "failed", str(err)
                if status != "ok":
                    shutil.rmtree(folder, ignore_errors=True)
            if status == "ok":
                tries.pop(e["id"], None)
                say("%s: ok" % e["id"])
            else:
                failed += 1
                tries[e["id"]] = {"tries": tries.get(e["id"], {}).get("tries", 0) + 1, "status": status, "reason": reason,
                                  "on": datetime.date.today().isoformat()}
                say("%s: %s: %s" % (e["id"], status, reason))
            store.write_json(tries_path, tries)
    say("%d captured, %d failed or blocked" % (len(todo[:limit]) - failed, failed))
    return 1 if failed or given_up else 0


def owner_step(st):
    return "sudo install -d -o %s -g %s -m 0755 %s" % (store.HUB_OS_USER, store.HUB_OS_USER, st.shared)


def need_shared(st):
    if not st.can_share():
        raise store.LibraryError("%s: only the OS user %s can write it; when it is missing the owner runs once: %s"
                                 % (st.shared, store.HUB_OS_USER, owner_step(st)))


def show_roots(st, say):
    for name, root in (("shared", st.shared), ("private", st.private)):
        there = os.path.isdir(root)
        say("%s: %s (%s)" % (name, root, size(tree_size(root)) if there else "missing"))
    if not os.path.isdir(st.shared):
        say("other OS users see no images until the owner runs once:\n  %s\nthen: opsctl ui-lib root --share" % owner_step(st))
    return 0


def share(st, say):
    """Copy this user's captures of the git library's entries to the shared root; the owner's own sites never."""
    need_shared(st)
    copied = 0
    with locked(st):
        for e in store.read_library(st.library)[0]:
            src = os.path.join(st.private, "captures", e["id"])
            if not os.path.isdir(src) or os.path.isdir(os.path.join(st.shared, "captures", e["id"])):
                continue
            full = no_room(st, st.shared)
            if full:
                say("stopped after %d: %s" % (copied, full))
                return RC_FULL
            with st.new_folder(st.shared, os.path.join("captures", e["id"])) as folder:
                shutil.copytree(src, folder)
            copied += 1
    say("%d captures copied to %s" % (copied, st.shared))
    return 0
