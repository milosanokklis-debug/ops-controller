"""Where the UI reference library lives and how it is read.

metadata  <checkout>/skills/ui-stages/library/<kind>.jsonl: in git, reaches every OS user through `opsctl update`
shared    /srv/ui-library: third-party captures; one OS user writes, every other one reads
private   ~/.local/share/ui-library (0700): captures while the shared root is missing or read-only

A root holds captures/<id>/ (the images and outline.json of one entry).
"""
import json
import os

from opsctl import config

KINDS = ("layouts", "navigation", "colors", "libraries", "animations")
IMAGE_KINDS = ("layouts", "navigation")
IMAGES = ("desktop", "phone", "desktop-full", "phone-full")
LIBRARY = os.path.join(config.HERE, "skills", "ui-stages", "library")
SHARED = "/srv/ui-library"


class LibraryError(Exception):
    pass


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
                problems.append("%s: kind %r is in %s.jsonl" % (e.get("id"), e.get("kind"), kind))
            if ids and str(e.get("id")) < ids[-1]:
                problems.append("%s: %s.jsonl is not sorted by id" % (e.get("id"), kind))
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

    def media_dirs(self, entry):
        return [os.path.join(r, "captures", entry["id"]) for r in self.roots()]

    def media_dir(self, entry):
        """The folder that holds this entry's images, or None when it is not captured."""
        return next((d for d in self.media_dirs(entry) if os.path.isdir(d)), None)
