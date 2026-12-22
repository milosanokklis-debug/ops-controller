"""Where the UI reference library lives and how it is read.

metadata  <checkout>/skills/ui-stages/library/<kind>.jsonl: in git, reaches every OS user through `opsctl update`
shared    /srv/ui-library: third-party captures; one OS user writes, every other one reads
private   ~/.local/share/ui-library (0700): the owner's sites, recent picks, and
          captures while the shared root is missing or read-only

A root holds captures/<id>/ (the images and outline.json of one entry) and own/<lane>/<id>/ (a site the owner made on
that lane: its images and entry.json). A lane never opens another lane's own/work or own/unset.
"""
import contextlib
import glob
import json
import os
import shutil

from opsctl import config, settings

KINDS = ("layouts", "navigation", "colors", "libraries", "animations")
IMAGE_KINDS = ("layouts", "navigation")
IMAGES = ("desktop", "phone", "desktop-full", "phone-full")
LIBRARY = os.path.join(config.HERE, "skills", "ui-stages", "library")
SHARED = "/srv/ui-library"
SHARED_WRITER = "agent"  # the hub lane's OS user on this PC
SHARING_LANES = ("personal", "hub")


class LibraryError(Exception):
    def __init__(self, message, rc=1):
        super().__init__(message)
        self.rc = rc


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return default
    except ValueError as e:
        raise LibraryError("%s: not JSON: %s" % (path, e))
    if type(data) is not type(default):
        raise LibraryError("%s: must hold a JSON %s" % (path, type(default).__name__))
    return data


def write_json(path, data):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def label(entry):
    """The entry's id for a message, safe to print."""
    i = entry.get("id")
    return i if isinstance(i, str) and i.isascii() and i.isprintable() else repr(i)


def read_library(folder):
    """(entries, problems) of the library's JSONL files; a line that is no JSON object is a problem, not an entry."""
    entries, problems = [], []
    for kind in KINDS:
        path = os.path.join(folder, kind + ".jsonl")
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.read().splitlines()
        except FileNotFoundError:
            continue
        except UnicodeDecodeError as err:
            problems.append("%s.jsonl: not UTF-8: %s" % (kind, err))
            continue
        ids = []
        for n, line in enumerate(lines, 1):
            try:
                e = json.loads(line)
            except ValueError:
                e = None
            if not isinstance(e, dict):
                problems.append("%s.jsonl:%d: not a JSON object" % (kind, n))
                continue
            if e.get("kind") != kind:
                problems.append("%s: kind %r is in %s.jsonl" % (label(e), e.get("kind"), kind))
            if ids and str(e.get("id")) < ids[-1]:
                problems.append("%s: %s.jsonl is not sorted by id" % (label(e), kind))
            ids.append(str(e.get("id")))
            entries.append(e)
    return entries, problems


class Store:
    def __init__(self, env=os.environ, library=LIBRARY, shared=SHARED):
        home = env.get("HOME") or os.path.expanduser("~")
        self.env, self.library, self.shared = env, library, shared
        self.private = os.path.join(env.get("XDG_DATA_HOME") or os.path.join(home, ".local", "share"), "ui-library")

    def roots(self):
        """The roots to read, best first."""
        return [r for r in (self.shared, self.private) if os.path.isdir(r)]

    def make_private(self):
        os.makedirs(self.private, exist_ok=True)
        os.chmod(self.private, 0o700)

    def can_share(self):
        return os.path.isdir(self.shared) and os.access(self.shared, os.W_OK | os.X_OK)

    def write_root(self):
        """The root that new captures go to."""
        if self.can_share():
            return self.shared
        self.make_private()
        return self.private

    @contextlib.contextmanager
    def new_folder(self, root, rel):
        """A path to build a folder at; it becomes <root>/<rel> when the block ends well and the folder exists.
        Shared folders are readable by every user, private ones by this user only."""
        dir_mode, file_mode = (0o755, 0o644) if root == self.shared else (0o700, 0o600)
        final = os.path.join(root, rel)
        parent = root
        for name in os.path.dirname(rel).split(os.sep):
            parent = os.path.join(parent, name)
            os.makedirs(parent, exist_ok=True)
            os.chmod(parent, dir_mode)
        tmp = os.path.join(root, ".new")
        shutil.rmtree(tmp, ignore_errors=True)
        yield tmp
        if os.path.isdir(tmp):
            os.chmod(tmp, dir_mode)
            for name in os.listdir(tmp):
                os.chmod(os.path.join(tmp, name), file_mode)
            os.rename(tmp, final)

    def entries(self):
        entries, problems = read_library(self.library)
        if problems:
            raise LibraryError("the library is broken (opsctl ui-lib check): %s" % problems[0])
        return entries + self.own_entries()

    def lane(self):
        try:
            return settings.load(self.env)["lane"] or "unset"
        except settings.SettingsError as e:
            raise LibraryError(str(e))

    def own_entries(self):
        """The owner's sites this lane may see, each with `own`: the lane that added it."""
        out = []
        for root in self.roots():
            for lane in sorted({*SHARING_LANES, self.lane()}):
                for path in sorted(glob.glob(os.path.join(glob.escape(root), "own", lane, "*", "entry.json"))):
                    out.append(dict(read_json(path, {}), own=lane))
        return out

    def named(self, ids):
        """The entries with these ids, in this order."""
        by_id = {e["id"]: e for e in self.entries()}
        unknown = [i for i in ids if i not in by_id]
        if unknown:
            raise LibraryError("no such entry: %s" % ", ".join(unknown), rc=2)
        return [by_id[i] for i in ids]

    def media_dirs(self, entry):
        return [os.path.join(r, *(["own", entry["own"]] if "own" in entry else ["captures"]), entry["id"]) for r in self.roots()]

    def media_dir(self, entry):
        """The folder that holds this entry's images, or None when it is not captured."""
        return next((d for d in self.media_dirs(entry) if os.path.isdir(d)), None)
