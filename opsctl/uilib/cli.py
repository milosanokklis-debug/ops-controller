"""opsctl ui-lib: the UI reference library, good sites to learn proportions, navigation, color and motion from.
Everything it prints is our own notes and file paths; learn from several entries, never clone one site."""
import argparse
import os
import sys

from opsctl.uilib import capture, check, store


def parser():
    p = argparse.ArgumentParser(prog="opsctl ui-lib", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="check the format, duplicates and counts; exit 1 on a problem")
    c.add_argument("--media", action="store_true", help="also find missing or broken images and folders with no entry")
    c = sub.add_parser("capture", help="save screenshots and an outline of entries' pages on this PC (never in git); "
                                       "exit 1 when a page failed, 3 when the library or the disk is full")
    c.add_argument("ids", nargs="*", metavar="id")
    c.add_argument("--missing", action="store_true", help="every layout and navigation entry with no capture yet")
    c.add_argument("--limit", type=int, help="at most this many pages")
    c.add_argument("--retry", action="store_true", help="also pages that failed twice")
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
        if a.cmd == "capture":
            if bool(a.ids) == a.missing:
                raise store.LibraryError("give ids or --missing", rc=2)
            return capture.run(st, a.ids, a.limit, a.retry, capture_page, say)
        return capture.share(st, say) if a.share else capture.show_roots(st, say)
    except store.LibraryError as e:
        print("opsctl ui-lib: %s" % e, file=err)
        return e.rc
