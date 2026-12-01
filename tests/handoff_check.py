"""Check that a handoff follows docs/handoff-template.md: python3 tests/handoff_check.py <handoff.md>.

Exit 0 when it does; else exit 1 and print one problem per line. The required sections come from the template
block in the doc, so the doc stays the one source.
"""
import os
import re
import sys

DOC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "handoff-template.md")


def template_block(doc):
    """The markdown inside the doc's handoff-template markers, without the code fence."""
    m = re.search(r"<!-- handoff-template:start -->\n```markdown\n(.*?)```\n<!-- handoff-template:end -->", doc, re.S)
    if not m:
        raise ValueError("no handoff-template block in the doc")
    return m.group(1)


def required_sections(doc_path=DOC):
    with open(doc_path) as f:
        return re.findall(r"(?m)^## (.+?)\s*$", template_block(f.read()))


def _sections(text):
    """[(name, body)] for each '## ' heading, in order."""
    parts = re.split(r"(?m)^## (.+?)\s*$", text)
    return [(parts[i], parts[i + 1]) for i in range(1, len(parts), 2)]


def _unfenced(text):
    """The text with CRLF made LF and every fenced code block's lines blanked (quoted headings are not sections)."""
    out, fenced = [], False
    for line in text.replace("\r\n", "\n").split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
            out.append("")
        else:
            out.append("" if fenced else line)
    return "\n".join(out)


def problems(text, required=None):
    required = required or required_sections()
    text = _unfenced(text)
    out = []
    if not re.match(r"\s*# \S", text):
        out.append("no '# <title>' line at the top")
    secs = _sections(text)
    names = [n for n, _ in secs]
    for name in required:
        if names.count(name) != 1:
            out.append("section '## %s' %s" % (name, "is missing" if name not in names else "appears more than once"))
    present = [n for n in names if n in required]
    if not out and present != required:
        out.append("sections out of order: want %s" % ", ".join(required))
    body = dict(secs)
    if "Steps" in body:
        steps = re.split(r"(?m)^(\d+)\. ", body["Steps"])[1:]
        if not steps:
            out.append("Steps has no numbered step (1. ...)")
        for i in range(0, len(steps), 2):
            n, want = int(steps[i]), i // 2 + 1
            if n != want:
                out.append("step %d is numbered %d (steps must run 1..n with no gaps)" % (want, n))
            if not re.search(r"(?m)^\s*(\*\*)?Check:(\*\*)?\s*\S", steps[i + 1]):
                out.append("step %d has no 'Check:' line" % n)
    if "Done when" in body and not re.search(r"(?m)^- \[ \] \S", body["Done when"]):
        out.append("Done when has no '- [ ]' item")
    return out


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
