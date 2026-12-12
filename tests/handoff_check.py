"""Check that a handoff follows docs/handoff-template.md: python3 tests/handoff_check.py <handoff.md>.

Exit 0 when it does; else exit 1 and print one problem per line. The logic lives in opsctl/handoff.py.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from opsctl.handoff import problems, required_sections, template_block  # noqa: E402,F401  (re-exported for the tests)


def main(argv):
    if len(argv) != 2:
        print("usage: handoff_check.py <handoff.md>", file=sys.stderr)
        return 2
    try:
        with open(argv[1]) as f:
            got = problems(f.read())
    except OSError as e:
        print("cannot read %s: %s" % (argv[1], e.strerror), file=sys.stderr)
        return 2
    for p in got:
        print(p)
    return 1 if got else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
