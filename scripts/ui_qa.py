#!/usr/bin/env python3
"""Static QA checks for the ui-qa stage (stdlib only).

Usage:
  ui_qa.py check-page <html> [<css>...] [--tokens tokens.css]
      "<file>:<line>: <rule-id>: <issue>" per fault, exit 1, else "ok". Rules: html-lang, img-alt, input-label,
      button-name, link-name, heading-order, duplicate-id, tabindex-positive, viewport-zoom, focus-outline-removed,
      reduced-motion, target-size, contrast, hard-coded-value. Heuristics, no layout engine: confirm in the browser.
      Limits: contrast reads 6-digit hex and oklch; target-size reads element selectors (a, button, input).
      --tokens names a CSS file whose custom properties resolve var(--x) in the contrast and target-size rules.
  ui_qa.py check-report <qa-report.md>
      First line PASS or FAIL; findings "- <file>:<line> - <issue> | check: <id> | stage: <tokens|components|layout|
      state|qa> | fixed|open"; a "screens:" line naming 1440 and 390; a "checks:" line. One problem per line, exit 1,
      else "ok". PASS with an open finding is a problem.
"""
import os
import re
import sys
from html.parser import HTMLParser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_components
import ui_tokens

RULES = ("html-lang", "img-alt", "input-label", "button-name", "link-name", "heading-order", "duplicate-id",
         "tabindex-positive", "viewport-zoom", "focus-outline-removed", "reduced-motion", "target-size", "contrast",
         "hard-coded-value")
STAGES = ("tokens", "components", "layout", "state", "qa")
MIN_TARGET_PX = 24
NO_LABEL_TYPES = ("hidden", "submit", "button", "reset", "image")
FINDING = re.compile(r"- (\S+:\d+) - (.+?) \| check: ([a-z0-9-]+) \| stage: (\S+) \| (fixed|open)")
RULE_BLOCK = re.compile(r"([^{}]+)\{([^{}]*)\}")
COMMENT = re.compile(r"/\*.*?\*/", re.S)
CUSTOM = re.compile(r"(--[\w-]+)\s*:\s*([^;]+)")
VAR = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,[^)]*)?\)")
ELEMENT = re.compile(r"(?<![\w.#:\[-])(button|a|input)(?![\w-])")


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.faults = []
        self.ids = {}
        self.label_for = set()
        self.inputs = []
        self.last_heading = 0
        self.stack = []
        self.styles = []
        self.in_style = False

    def fault(self, rule, text):
        self.faults.append((self.getpos()[0], rule, text))

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        line = self.getpos()[0]
        if tag == "style":
            self.in_style = True
            self.styles.append((line, ""))
        for open_ in self.stack:
            if a.get("aria-label"):
                open_["text"] += a["aria-label"]
            if tag == "img":
                open_["text"] += a.get("alt") or ""
        if tag == "html" and not a.get("lang"):
            self.fault("html-lang", "<html> has no lang attribute")
        if tag == "img" and "alt" not in a:
            self.fault("img-alt", "<img> has no alt attribute (use alt=\"\" for decoration)")
        if tag == "meta" and a.get("name") == "viewport":
            c = (a.get("content") or "").lower()
            m = re.search(r"maximum-scale\s*=\s*([\d.]+)", c)
            if re.search(r"user-scalable\s*=\s*(no|0)", c) or (m and float(m.group(1)) < 2):
                self.fault("viewport-zoom", "viewport blocks pinch zoom: %s" % c)
        if re.fullmatch(r"h[1-6]", tag):
            level = int(tag[1])
            if self.last_heading and level > self.last_heading + 1:
                self.fault("heading-order", "<%s> follows <h%d>" % (tag, self.last_heading))
            self.last_heading = level
        if a.get("id"):
            if a["id"] in self.ids:
                self.fault("duplicate-id", "id %r also used on line %d" % (a["id"], self.ids[a["id"]]))
            self.ids.setdefault(a["id"], line)
        if (a.get("tabindex") or "").strip().isdigit() and int(a["tabindex"]) > 0:
            self.fault("tabindex-positive", "tabindex=%s changes the tab order" % a["tabindex"])
        if tag == "label" and a.get("for"):
            self.label_for.add(a["for"])
        if tag in ("button", "label") or (tag == "a" and "href" in a):
            self.stack.append({"tag": tag, "line": line, "named": bool(a.get("aria-label") or a.get("aria-labelledby")
                                                                      or a.get("title")), "text": ""})
        if tag in ("input", "select", "textarea") and a.get("type", "text").lower() not in NO_LABEL_TYPES:
            named = a.get("aria-label") or a.get("aria-labelledby") or a.get("title")
            self.inputs.append((line, a.get("id"), bool(named), any(s["tag"] == "label" for s in self.stack)))

    def handle_data(self, data):
        if self.in_style:
            self.styles[-1] = (self.styles[-1][0], self.styles[-1][1] + data)
        for open_ in self.stack:
            open_["text"] += data

    def handle_endtag(self, tag):
        if tag == "style":
            self.in_style = False
        for i in range(len(self.stack) - 1, -1, -1):
            open_ = self.stack[i]
            if open_["tag"] == tag:
                del self.stack[i:]
                if tag != "label" and not open_["named"] and not open_["text"].strip():
                    rule = "button-name" if tag == "button" else "link-name"
                    self.faults.append((open_["line"], rule, "<%s> has no accessible name" % tag))
                break

    def finish(self):
        for line, id_, named, wrapped in self.inputs:
            if not (named or wrapped or id_ in self.label_for):
                self.faults.append((line, "input-label", "form control has no label"))


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except UnicodeDecodeError as e:
        raise OSError(0, "not UTF-8 text") from e


def parse_html(path):
    page = _Page()
    page.feed(_read(path))
    page.close()
    page.finish()
    return page


def _strip_comments(text):
    return COMMENT.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)


def _blocks(text):
    text = _strip_comments(text)
    for m in RULE_BLOCK.finditer(text):
        selector = m.group(1).strip()
        line = text.count("\n", 0, m.start(1) + len(m.group(1)) - len(m.group(1).lstrip())) + 1
        decls = {}
        for d in m.group(2).split(";"):
            if ":" in d:
                k, v = d.split(":", 1)
                decls[k.strip().lower()] = v.strip()
        yield line, selector, decls


def _variables(texts):
    out = {}
    for text in texts:
        for _, _, decls in _blocks(text):
            out.update({k: v for k, v in decls.items() if k.startswith("--")})
    return out


def _resolve(value, variables, depth=0):
    if depth > 8:
        return value
    return VAR.sub(lambda m: _resolve(variables.get(m.group(1), m.group(0)), variables, depth + 1), value)


def _px(value):
    m = re.fullmatch(r"([\d.]+)(px|rem|em)", value.strip())
    return float(m.group(1)) * (1 if m.group(2) == "px" else 16) if m else None


def _color(value):
    value = value.strip()
    return ui_tokens._parse_color(value) if re.fullmatch(r"#[0-9a-fA-F]{6}|oklch\([^)]*\)", value) else None


def _focus_ring_defined(text):
    return any(":focus-visible" in sel and (d.get("outline") or "x").split(" ")[0] not in ("none", "0")
               for _, sel, d in _blocks(text))


def check_css(path, text, variables, all_css, first_line=1):
    out = []
    first_motion = None
    for line, selector, decls in _blocks(text):
        decls = {k: _resolve(v, variables) for k, v in decls.items()}
        if decls.get("outline", "").split(" ")[0] in ("none", "0") and not _focus_ring_defined(all_css):
            out.append((line, "focus-outline-removed", "%s removes the outline and no :focus-visible rule exists" % selector))
        for prop in ("animation", "animation-name", "transition", "transition-property"):
            if decls.get(prop) and not re.match(r"none|0s$", decls[prop]) and first_motion is None:
                first_motion = (line, selector)
        if ELEMENT.search(selector):
            for prop in ("width", "height", "min-width", "min-height"):
                size = _px(decls.get(prop, ""))
                if size is not None and size < MIN_TARGET_PX:
                    out.append((line, "target-size", "%s sets %s %s, under %d px" % (selector, prop, decls[prop], MIN_TARGET_PX)))
        fg, bg = _color(decls.get("color", "")), _color(decls.get("background-color") or decls.get("background", ""))
        if fg and bg:
            ratio = ui_tokens.contrast(fg, bg)
            if ratio < ui_tokens.MIN_CONTRAST:
                out.append((line, "contrast", "%s text contrast %.2f to 1, needs %s" % (selector, ratio, ui_tokens.MIN_CONTRAST)))
    if first_motion and not re.search(r"@media[^{]*prefers-reduced-motion", all_css):
        out.append((first_motion[0], "reduced-motion", "%s animates and no prefers-reduced-motion block exists" % first_motion[1]))
    return ["%s:%d: %s: %s" % (path, line + first_line - 1, rule, msg) for line, rule, msg in out]


def check_page(html, css=(), tokens=None):
    texts = {}
    problems = []
    for path in list(css) + ([tokens] if tokens else []):
        try:
            texts[path] = _read(path)
        except OSError as e:
            problems.append("%s: cannot read: %s" % (path, e.strerror))
    inline = []
    try:
        page = parse_html(html)
        inline = page.styles
        problems += ["%s:%d: %s: %s" % (html, line, rule, text) for line, rule, text in sorted(page.faults)]
    except OSError as e:
        problems.append("%s: cannot read: %s" % (html, e.strerror))
    all_css = _strip_comments("\n".join(list(texts.values()) + [t for _, t in inline]))
    variables = _variables(list(texts.values()) + [t for _, t in inline])
    for path in css:
        if path in texts:
            problems += check_css(path, texts[path], variables, all_css)
    for line, text in inline:
        problems += check_css(html, text, variables, all_css, line)
    sources = [p for p in [html] + list(css) if os.path.isfile(p)]
    problems += [p.replace(": hard-coded", ": hard-coded-value: hard-coded", 1) for p in ui_components.check_source(sources)
                 if "cannot read" not in p]
    return problems


def check_report(path):
    try:
        lines = _read(path).splitlines()
    except OSError as e:
        return ["%s: cannot read: %s" % (path, e.strerror)]
    out = []
    if not lines or lines[0].strip() not in ("PASS", "FAIL"):
        out.append("line 1: must be PASS or FAIL")
    verdict = lines[0].strip() if lines else ""
    for n, line in enumerate(lines, 1):
        if not line.startswith("- "):
            continue
        m = FINDING.fullmatch(line)
        if not m:
            if "stage:" not in line:
                out.append("line %d: finding is missing stage (one of %s)" % (n, ", ".join(STAGES)))
            else:
                out.append("line %d: finding must be '- <file>:<line> - <issue> | check: <id> | stage: <stage> | fixed|open'" % n)
        elif m.group(4) not in STAGES:
            out.append("line %d: stage %r is not one of %s" % (n, m.group(4), ", ".join(STAGES)))
        elif m.group(5) == "open" and verdict == "PASS":
            out.append("line %d: PASS with an open finding" % n)
    screens = next((ln for ln in lines if ln.startswith("screens:")), None)
    if screens is None or not re.search(r"\b1440\b", screens) or not re.search(r"\b390\b", screens):
        out.append("screens: line must name 1440 and 390")
    if not any(ln.startswith("checks:") and ln[7:].strip() for ln in lines):
        out.append("checks: line is missing or empty")
    return out


def main(argv):
    if argv[:1] == ["check-page"] and len(argv) > 1 and argv[1] != "--tokens":
        args, tokens = argv[1:], None
        if "--tokens" in args:
            i = args.index("--tokens")
            if i + 1 >= len(args):
                print(__doc__, file=sys.stderr)
                return 2
            tokens, args = args[i + 1], args[:i] + args[i + 2:]
        problems = check_page(args[0], args[1:], tokens)
    elif len(argv) == 2 and argv[0] == "check-report":
        problems = check_report(argv[1])
    else:
        print(__doc__, file=sys.stderr)
        return 2
    print("\n".join(problems) if problems else "ok")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
