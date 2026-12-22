"""`opsctl ui-lib add-own`: a site the owner made and likes. It never enters git; a work site stays with the work lane."""
import json
import os
import shutil

from opsctl.uilib import capture, check, store

MAX_IMAGE = 5 * 1024 ** 2


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            e = json.load(f)
    except (OSError, ValueError) as err:
        raise store.LibraryError("--file: cannot read %s: %s" % (path, err), rc=2)
    if not isinstance(e, dict):
        raise store.LibraryError("--file: %s must hold one JSON object (skills/ui-stages/library/FORMAT.md)" % path, rc=2)
    return e


def _refuse_bad(st, e):
    problems = check.format_problems(e) or [p for p in check.duplicate_problems(st.entries() + [e])
                                            if p.startswith(e["id"] + ": ")]
    if problems:
        raise store.LibraryError("\n".join(problems), rc=2)
    if any(os.path.exists(os.path.join(r, "own", e["id"])) for r in st.roots()):
        raise store.LibraryError("%s: this id is taken" % e["id"], rc=2)


def _screenshots(paths):
    """{file name to store: source path}"""
    out = {}
    for name, path in zip(("desktop", "phone"), paths):
        kind = check.image_kind(path) if os.path.isfile(path) else None
        if not kind or os.path.getsize(path) > MAX_IMAGE:
            raise store.LibraryError("--images: %s is not a PNG, JPEG or WebP image of at most 5 MB" % path, rc=2)
        out["%s.%s" % (name, kind)] = path
    return out


def add(st, path, images, shared, capture_page, say):
    lane = st.lane()
    if shared and lane not in store.SHARING_LANES:
        raise store.LibraryError("--shared: not on lane %s; only a site of the personal or hub lane may be shared" % lane, rc=2)
    if shared and not st.can_share():
        raise store.LibraryError("%s is missing or not writable: %s" % (st.shared, capture.owner_step(st)))
    e = _read(path)
    _refuse_bad(st, e)
    screenshots = _screenshots(images or [])
    st.make_private()
    root = st.shared if shared else st.private
    with capture.locked(st):
        full = capture.no_room(root)
        if full:
            say("stopped: %s" % full)
            return capture.RC_FULL
        with st.new_folder(root, os.path.join("own", e["id"])) as folder:
            os.makedirs(folder)
            for name, src in screenshots.items():
                shutil.copyfile(src, os.path.join(folder, name))
            status, reason = ("ok", None) if images else capture_page(e["url"], folder)
            if status == "ok":
                store.write_json(os.path.join(folder, "entry.json"), dict(e, own=lane))
            else:
                shutil.rmtree(folder)
    if status != "ok":
        raise store.LibraryError("%s: %s: %s; nothing was stored (a site behind a login: --images <desktop> <phone>)"
                                 % (e["id"], status, reason))
    say("%s: stored in %s for %s" % (e["id"], root, "every lane" if shared else
                                    "the work lane only" if lane == "work" else "this OS user"))
    return 0
