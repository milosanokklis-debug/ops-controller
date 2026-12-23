"""Entries, folders and a CLI runner for the UI reference library tests."""
import copy
import io
import json
import os

HOST = {"layouts": "layout", "navigation": "nav", "colors": "color", "libraries": "lib", "animations": "anim"}
WHY = "A calm grid with one strong heading per band, so the eye always knows where to go next."
BORROW = "Give each section one idea, and let the space around it do the work of a border."
PALETTE = {"background": "#ffffff", "surface": "#f5f5f5", "text": "#111111", "muted": "#666666", "primary": "#0044cc",
           "on_primary": "#ffffff", "border": "#dddddd", "accent": "#ff6600"}
EXTRA = {
    "layouts": {"sections": ["header", "hero", "features", "footer"], "grid": "12 columns, 1200px wide, 24px gaps",
                "type_scale": "64/32/20/16", "density": "airy"},
    "navigation": {"how": "A top bar that hides on scroll down and returns on scroll up.",
                   "phone": "A full-screen sheet opened by a menu button.",
                   "a11y": "The button has aria-expanded and focus moves into the sheet.",
                   "reduced_motion": "The bar stays fixed and the sheet appears at once."},
    "colors": {"measured": True, "schemes": {"light": PALETTE},
               "contrast": {"light": {"text": 18.9, "muted": 5.7, "on_primary": 7.8}}},
    "libraries": {"license": "MIT", "framework": ["react"], "best_at": "Unstyled, accessible primitives."},
}
EXTRA["animations"] = EXTRA["navigation"]


def entry(kind, name="a", **over):
    e = {"id": "%s-%s" % (HOST[kind], name), "kind": kind, "title": "Sample %s" % name,
         "url": "https://%s-%s.example.com/" % (HOST[kind], name), "uses": ["landing"], "styles": ["minimal"],
         "mode": "light", "found_on": {"name": "Gallery", "url": "https://gallery.example.com/", "award": None},
         "read_on": "2026-12-01", "why": WHY, "borrow": BORROW}
    e.update(copy.deepcopy(EXTRA[kind]))
    if kind == "navigation":
        e["pattern"] = "%s-%s" % (HOST[kind], name)
    e.update(over)
    return e


def one_of_each():
    return [entry(k) for k in HOST]


def write_library(folder, entries):
    os.makedirs(folder, exist_ok=True)
    for kind in HOST:
        with open(os.path.join(folder, kind + ".jsonl"), "w") as f:
            for e in sorted((e for e in entries if e["kind"] == kind), key=lambda e: e["id"]):
                f.write(json.dumps(e) + "\n")


def webp(size=100):
    return b"RIFF" + (size + 4).to_bytes(4, "little") + b"WEBP" + b"x" * size


def write_images(root, entry_id, names=("desktop", "phone", "desktop-full", "phone-full"), data=None):
    d = os.path.join(root, "captures", entry_id)
    os.makedirs(d, exist_ok=True)
    for n in names:
        with open(os.path.join(d, n + ".webp"), "wb") as f:
            f.write(webp() if data is None else data)
    return d


class Pc:
    """One OS user on a PC: a home, a library folder and a path for the shared root (not created)."""

    def __init__(self, tmp, entries=(), lane="personal"):
        self.home = os.path.join(tmp, "home")
        self.library = os.path.join(tmp, "library")
        self.shared = os.path.join(tmp, "srv", "ui-library")
        self.private = os.path.join(self.home, ".local", "share", "ui-library")
        self.env = {"HOME": self.home, "PATH": os.environ["PATH"]}
        write_library(self.library, entries)
        self.set_lane(lane)

    def set_lane(self, lane):
        path = os.path.join(self.home, ".config", "opsctl", "settings.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump({"lane": lane}, f)

    def run(self, *argv, **kw):
        try:
            from opsctl.uilib import cli
        except ImportError as e:
            raise AssertionError("opsctl ui-lib is missing: %s" % e)
        out, err = io.StringIO(), io.StringIO()
        rc = cli.main(list(argv), env=self.env, library=self.library, shared=self.shared, out=out, err=err, **kw)
        return rc, out.getvalue(), err.getvalue()
