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


STEP = re.compile(r"(?m)^\d+\. ")
DONE_ITEM = re.compile(r"(?m)^- \[[ xX]\] (?=\S)")
MARK = "(after merge)"
AFTER_MERGE_WORDS = re.compile(
    r"(?i)\b(after (the )?(merge|deploy(ment)?)\b(?![ -](webhook|script|hook|job|step|workflow))"
    r"|once (it is |it's |the PR is )?merged\b|post-(merge|deploy)\b|open the PR, (merge|deploy)\b)")


def label(key):
    """How a message names a proof key: "step 3", "done:2"."""
    return key if ":" in key else "step " + key


def _title(step):
    """A step's title on one line: its leading **bold** text, else its first line."""
    m = re.match(r"\*\*(.+?)\*\*", step, re.S)
    return " ".join((m.group(1) if m else step.split("\n")[0]).split())


def items(text):
    """[(proof key, title or item text)]: the steps in order, then the Done-when items."""
    steps = STEP.split(_body(text, "Steps"))[1:]
    done = DONE_ITEM.split(_body(text, "Done when"))[1:]
    return [(str(i), _title(s)) for i, s in enumerate(steps, 1)] + [
        ("done:%d" % j, " ".join(d.split())) for j, d in enumerate(done, 1)]


def after_merge(text):
    """The proof keys of the steps and Done-when items marked `(after merge)`: proven only once the PRs are merged."""
    return [key for key, words in items(text) if words.startswith(MARK)]


def _after_merge_problems(text):
    out, found, marked = [], items(text), after_merge(text)
    for key, words in found:
        m = None if key in marked else AFTER_MERGE_WORDS.search(re.sub(r"`[^`]*`", "", words))
        if m:
            out.append("%s says '%s': start it with '%s' when only the merge or deploy can prove it, or reword it so it "
                       "is proven before the merge" % (label(key), m.group(0), MARK))
    steps = [key for key, _ in found if ":" not in key]
    if steps and set(steps) <= set(marked):
        return out + ["every step is marked '%s': at least one step must be proven before the merge" % MARK]
    first = next((i for i, key in enumerate(steps) if key in marked), len(steps))
    return out + ["step %s comes after a step marked '%s': marked steps come last" % (key, MARK)
                  for key in steps[first:] if key not in marked]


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
    return out + _after_merge_problems(text)


def _body(text, name):
    return dict(_sections(_unfenced(text or ""))).get(name, "")


def steps(text):
    """How many numbered steps the handoff's '## Steps' has."""
    return len(STEP.findall(_body(text, "Steps")))


def record_only(text):
    """The numbers of the steps that change no file: every 'Files:' line of the step says `none` or `none expected`,
    with an optional note in brackets, then an optional note after `;` that names no path (no `/`, backtick or dot
    inside it)."""
    out = set()
    for i, step in enumerate(STEP.split(_body(text, "Steps"))[1:], 1):
        files = re.findall(r"(?m)^\s*(?:\*\*)?Files:(?:\*\*)?(.*)$", step)
        if files and all(re.fullmatch(r"\s*none(\s+expected)?\s*(\([^()]*\))?\s*(;[^/`.]*\.?)?\s*", f) for f in files):
            out.add(i)
    return out


def done_items(text):
    """How many '- [ ]' items the handoff's '## Done when' has."""
    return len(DONE_ITEM.findall(_body(text, "Done when")))
