"""opsctl ui-lib: the UI reference library, good sites to learn proportions, navigation, color and motion from.
Everything it prints is our own notes and file paths; learn from several entries, never clone one site."""
import argparse
import os
import sys

from opsctl.uilib import capture, check, direction, own, search, sheet, store


def _count(text):
    n = int(text)
    if n < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return n


def parser():
    p = argparse.ArgumentParser(prog="opsctl ui-lib", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("search", help="a few varied entries of one kind, three short lines each; the next search shows others")
    c.add_argument("--kind", choices=store.KINDS, required=True)
    c.add_argument("--use", choices=check.USES)
    c.add_argument("--style", choices=check.STYLES)
    c.add_argument("--color", help="#rrggbb or one of %s" % ", ".join(search.COLOR_NAMES))
    c.add_argument("--mode", choices=("light", "dark"))
    c.add_argument("--limit", type=_count, default=5)
    c.add_argument("--seed", type=int, help="repeatable, and not remembered as shown")
    c = sub.add_parser("show", help="one full entry with its image paths")
    c.add_argument("id")
    c = sub.add_parser("pick", help="note the entries a project borrows from, so later searches rank them lower")
    c.add_argument("ids", nargs="+", metavar="id")
    c.add_argument("--project", required=True)
    c = sub.add_parser("check-direction", help="check a written direction (skills/ui-stages/direction.md): real ids, "
                                               "different sites, no recent pick of another project; exit 1 on a problem")
    c.add_argument("file")
    c.add_argument("--project", required=True)
    c = sub.add_parser("check", help="check the format, duplicates and counts; exit 1 on a problem")
    c.add_argument("--media", action="store_true", help="also find missing or broken images and folders with no entry")
    c = sub.add_parser("capture", help="save screenshots and an outline of entries' pages on this PC (never in git); "
                                       "exit 1 when a page failed or was skipped, 3 when the library or the disk is full")
    c.add_argument("ids", nargs="*", metavar="id")
    c.add_argument("--missing", action="store_true", help="every layout and navigation entry with no capture yet")
    c.add_argument("--limit", type=_count, help="at most this many pages")
    c.add_argument("--retry", action="store_true", help="also pages that failed twice")
    sub.add_parser("sheet", help="write one page with every entry and its images on this PC (never in git); prints its path")
    c = sub.add_parser("add-own", help="add a site the owner made and likes: kept on this PC, never in git; a work-lane "
                                       "site is seen by the work lane only")
    c.add_argument("--file", required=True, help="one entry as JSON (skills/ui-stages/library/FORMAT.md)")
    c.add_argument("--images", nargs=2, metavar=("DESKTOP", "PHONE"), help="screenshots of a site behind a login")
    c.add_argument("--shared", action="store_true", help="for every lane on this PC (not from the work lane)")
    c = sub.add_parser("root", help="where the images are, their size, and the owner's one-time step")
    c.add_argument("--share", action="store_true", help="copy this user's third-party captures to the shared root")
    return p


def main(argv, env=None, library=store.LIBRARY, shared=store.SHARED, out=None, err=None,
         capture_page=capture.capture_page):
    a = parser().parse_args(argv)
    out, err = out or sys.stdout, err or sys.stderr
    st = store.Store(os.environ if env is None else env, library, shared)

    def say(text):
        print(text, file=out, flush=True)
    try:
        if a.cmd == "check":
            lines, rc = check.run(st, a.media)
            say("\n".join(lines))
            return rc
        if a.cmd == "search":
            return search.search(st, a, say)
        if a.cmd == "show":
            return search.show(st, a.id, say)
        if a.cmd == "pick":
            return search.pick(st, a.ids, a.project, say)
        if a.cmd == "check-direction":
            return direction.run(st, a.file, a.project, say)
        if a.cmd == "capture":
            if bool(a.ids) == a.missing:
                raise store.LibraryError("give ids or --missing", rc=2)
            return capture.run(st, a.ids, a.limit, a.retry, capture_page, say)
        if a.cmd == "sheet":
            return sheet.write(st, say)
        if a.cmd == "add-own":
            return own.add(st, a.file, a.images, a.shared, capture_page, say)
        return capture.share(st, say) if a.share else capture.show_roots(st, say)
    except store.LibraryError as e:
        print("opsctl ui-lib: %s" % e, file=err)
        return e.rc
