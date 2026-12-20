"""Check that a handoff follows docs/handoff-template.md. The required sections come from the template block in
the doc, so the doc stays the one source."""
import os
import re

DOC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "handoff-template.md")


def template_block(doc):
    """The markdown inside the doc's handoff-template markers, without the code fence."""
    m = re.search(r"<!-- handoff-template:start -->\n```markdown\n(.*?)```\n<!-- handoff-template:end -->", doc, re.S)
    if not m:
        raise ValueError("no handoff-template block in the doc")
    return m.group(1)


def required_sections():
    with open(DOC) as f:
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


# proof-first: what the job is about is shown, not asserted: a path:line (or range) or a `$ command`.
EVIDENCE = r"(?m)^- Evidence:.*([^\s:`]+:[1-9]\d*(-[1-9]\d*)?\b|`\$ [^`]+`)"


def problems(text):
    required = required_sections()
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
            if not re.search(r"(?m)^\s*(\*\*)?Proof:(\*\*)?\s*\S", steps[i + 1]):
                out.append("step %d has no 'Proof:' line" % n)
    if "Context" in body and not re.search(EVIDENCE, body["Context"]):
        out.append("Context: Evidence needs a file:line or command")
    if "Done when" in body and not re.search(r"(?m)^- \[ \] \S", body["Done when"]):
        out.append("Done when has no '- [ ]' item")
    return out


def _body(text, name):
    return dict(_sections(_unfenced(text or ""))).get(name, "")


def steps(text):
    """How many numbered steps the handoff's '## Steps' has."""
    return len(re.findall(r"(?m)^\d+\. ", _body(text, "Steps")))


def done_items(text):
    """How many '- [ ]' items the handoff's '## Done when' has."""
    return len(re.findall(r"(?m)^- \[[ xX]\] \S", _body(text, "Done when")))
