"""`opsctl ui-lib sheet`: one static page on this PC that shows the whole library. The owner's own sites are left out,
because every user of the PC can read the shared root."""
import html
import os
import urllib.parse

from opsctl import settings
from opsctl.uilib import check, store

NAME = "contact-sheet.html"
CSS = """
:root { color-scheme: light dark; font: 14px/1.45 system-ui, sans-serif }
body { margin: 0 auto; padding: 24px; max-width: 1800px }
nav a { margin-right: 16px }
.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(420px, 1fr)); gap: 24px }
article { border: 1px solid #8886; border-radius: 8px; padding: 12px; overflow-wrap: anywhere }
h3 { margin: 8px 0 4px; font-size: 16px }
p { margin: 4px 0 }
.shots { display: flex; gap: 8px; align-items: flex-start }
.shots img { background: #8883; height: auto; min-width: 0 }
.swatches { display: grid; grid-template-columns: repeat(8, 1fr); height: 48px }
small { opacity: .75 }
"""


def _images(st, root, e):
    folder = st.media_dir(e)
    if not folder:
        return "<p>not captured</p>"
    if os.path.dirname(os.path.dirname(folder)) == root:
        base = urllib.parse.quote(os.path.relpath(folder, root))
    else:
        base = "file://" + urllib.parse.quote(folder)
    return '<div class="shots">%s</div>' % "".join(
        '<img loading="lazy" width="%d" height="%d" style="flex:%d" src="%s/%s.webp" alt="%s, %s">'
        % (width, height, width, html.escape(base), name, html.escape(e["title"]), name)
        for name, width, height in (("desktop", 1440, 900), ("phone", 390, 844)))


def _palettes(e):
    out = []
    for mode, scheme in e["schemes"].items():
        swatches = "".join('<span title="%s %s" style="background:%s"></span>' % (r, scheme[r], scheme[r]) for r in check.ROLES)
        ratios = ", ".join("%s %s" % pair for pair in e["contrast"][mode].items())
        out.append('<div class="swatches">%s</div><p><small>%s: %s<br>contrast: %s</small></p>'
                   % (swatches, mode, " ".join("%s %s" % (r, scheme[r]) for r in check.ROLES), ratios))
    return "".join(out)


def _article(st, root, e):
    picture = _images(st, root, e) if e["kind"] in store.IMAGE_KINDS else _palettes(e) if e["kind"] == "colors" else ""
    title, url, why, borrow = (html.escape(e[k]) for k in ("title", "url", "why", "borrow"))
    tags = html.escape(" | ".join([e["id"], ", ".join(e["uses"]), ", ".join(e["styles"]), e["mode"]]))
    return ('<article id="%s">%s<h3><a href="%s" rel="noreferrer">%s</a></h3><p><small>%s</small></p>'
            '<p><strong>Why:</strong> %s</p><p><strong>Borrow:</strong> %s</p></article>' % (e["id"], picture, url, title, tags, why, borrow))


def _groups(kind, entries):
    """[(heading, entries)]: layouts by their first page type, the other kinds in one group."""
    if kind != "layouts":
        return [("", entries)]
    by_use = [(use, [e for e in entries if e["uses"][0] == use]) for use in check.USES]
    return [("<h3>%s (%d)</h3>" % (use, len(of)), of) for use, of in by_use if of]


def write(st, say):
    entries, problems = store.read_library(st.library)
    problems = problems or [p for e in entries for p in check.format_problems(e)]
    if problems:
        raise store.LibraryError("the library is broken (opsctl ui-lib check): %s" % problems[0])
    root = st.write_root()
    kinds = [(kind, [e for e in entries if e["kind"] == kind]) for kind in store.KINDS]
    page = ['<!doctype html><html lang="en"><meta charset="utf-8"><title>UI reference library</title><style>%s</style>'
            "<h1>UI reference library</h1><nav>" % CSS]
    page += ['<a href="#kind-%s">%s (%d)</a>' % (kind, kind, len(of)) for kind, of in kinds]
    page.append("</nav>")
    for kind, of in kinds:
        page.append('<h2 id="kind-%s">%s (%d)</h2>' % (kind, kind, len(of)))
        for heading, group in _groups(kind, of):
            page.append('%s<div class="grid">%s</div>' % (heading, "\n".join(_article(st, root, e) for e in group)))
    path = os.path.join(root, NAME)
    settings.write_atomic(path, "\n".join(page), 0o644 if root == st.shared else 0o600)
    say(path)
    return 0
