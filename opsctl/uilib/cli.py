"""opsctl ui-lib: the UI reference library, good sites to learn proportions, navigation, color and motion from.
Everything it prints is our own notes and file paths; learn from several entries, never clone one site."""
import argparse
import os
import sys

from opsctl.uilib import check, store


def parser():
    p = argparse.ArgumentParser(prog="opsctl ui-lib", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="check the format, duplicates and counts; exit 1 on a problem")
    c.add_argument("--media", action="store_true", help="also find missing or broken images and folders with no entry")
    return p


def main(argv, env=None, library=store.LIBRARY, shared=store.SHARED, out=None, err=None):
    a = parser().parse_args(argv)
    out, err = out or sys.stdout, err or sys.stderr
    st = store.Store(os.environ if env is None else env, library, shared)
    lines, rc = check.run(st, a.media)
    print("\n".join(lines), file=out)
    return rc
