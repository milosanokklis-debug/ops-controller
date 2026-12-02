# Extraction: a reference turned into an abstract design language (director only)

Your output lets a builder who never saw the reference make a page with the same feel, and holds nothing the
reference's owner could call theirs.

## What transfers and what never does
| Transfers (ideas) | Never transfers |
|---|---|
| Grid, gutters, section order and rhythm | Brand name, wordmark, logo shape, product names |
| Type classification and scale ("geometric sans, demi, 58/1.2") | The font itself, or naming it as the font to use |
| Colour roles and relationships, hexes re-derived (shift each a little) | Any sentence of copy, headline or label wording |
| Motion grammar: what moves, when, how long, which easing | Any image, video, illustration, icon or 3D model |
| Density, whitespace ratios, radii, rule weights | Markup, class names, CSS, JS, shaders |
| The kind of signature move ("strands lit from one side") | The composition of a specific image |

## The transposition rule
Matching a reference means a visitor says "same school", not "same site". A build that overlays the reference's
screenshot is a copy even when every word, image and colour is new.
- Keep the grammar: grid module, type scale relationships, colour roles, density, rule weights, motion grammar, the
  kind of signature move.
- Change the sentence: carry no measured x/y positions or band-by-band proportions across. Re-compose the hero and at
  least every second band (mirror it, move the weight, change the element count, aspect ratios and order). In §5
  say per band what you changed ("ref: object right, text left → ours: object left over 7 columns, text right").
- Small distinctive widgets (a counter disc, a boxed selector, a footer block) are expression too: solve the same
  need another way.
- Describe assets from our own subject, never as a paraphrase of a reference image: different object, angle,
  arrangement and count. Take only the role ("a quiet white-on-pale plate").
- Invent the brand in the same sector (name, one-line proposition, all copy); not the reference's, not a real company.

## Procedure
1. Look: capture each reference page with the browser tools at 1440 and 390 (full page and a few scroll stops) into
   `<work>/refs/<ref>/` as `1440-<n>.png` and `390-<n>.png`. Hide a cookie wall with an injected style; never click
   accept and never sign in anywhere.
2. Measure: read computed styles with the browser tools' evaluate (type scale, colours, radii, durations, easings) into
   `<work>/refs/<ref>/detected.json`. Mark each value in the spec `detected`, `measured` (from a capture) or
   `inferred`.
3. Name the signature in one sentence, and one more on why it works for this subject.
4. List at most seven supporting traits, ranked, each testable ("hairline rule under the header, full width").
5. Map fonts by classification to the project's own fonts (or OFL fonts it ships); say what is lost.
6. Re-derive the palette: each colour a role and one job. A CTA colour never becomes a background.
7. Wireframe each section in ASCII at 1440 and 390, with px or vh heights and grid columns.
8. Write the motion score: load sequence (ordered, ms, easing), scroll behaviour per section, hover and focus, the
   reduced-motion fallback for each.
9. Write the asset list: id, purpose, size, format, tier, and a description from the subject up. No brand, artist,
   site or URL in any description.
10. Write all content: brand, nav, every headline and paragraph, realistic data. No lorem, no "Acme".
11. Write `<work>/refs/<ref>/banned-terms`: the reference's brand, product and people names, domain, distinctive
    phrases, one per line (matching is whole-word, case-insensitive; do not list ordinary words you need). The ui-forge
    Builder copies it to a git-excluded `<site>/.banned-terms` for the checks; `DESIGN.md` never names the reference.
12. Self-audit against `anti-slop.md`, then list three ways the build could drift generic and the rule that blocks
    each.

## Directions (every job, before the owner's pick)
Write three direction briefs `<work>/directions/r<n>/{A,B,C}.md`, each with its own world bible (see `assets.md`),
hexes, type, layout in words, signature move and a one-line note, then stop and return. The assets role turns them
into style-frame requests, the ui-forge Builder generates them and the owner picks one; you then write `DESIGN.md`
to the picked brief and frames, with its world bible verbatim in §7a.

## DESIGN.md skeleton
```
# <Fictional brand>: design spec
## 0. Brief and reference role   (what we make; the reference described without its name; what we take and change)
## 1. Signature move             (one sentence, why, exact construction)
## 2. Supporting traits          (at most 7, ranked, testable)
## 3. Tokens                     (a CSS :root block: colours, type sizes, spacing, radii, rules, z-layers, easings, durations)
## 4. Type                       (families, their files and licence, @font-face list, scale table)
## 5. Layout                     (grid, gutters, breakpoints, ASCII wireframes at 1440 and 390, what changed per band)
## 6. Motion score               (load, scroll, hover and focus, reduced motion)
## 7. Assets required            (id | file | size | tier | description | used in); 7a world bible; 7b effects plan
## 8. Content                    (all copy and data)
## 9. Provenance table           (each value: detected | measured | inferred | given | decided)
## 10. Drift guards              (3 failure modes and the rule that blocks each)
## 11. Definition of done        (the checks the builder and the critic run)
```
One primary reference per site. With several, keep the primary's signature and take at most two details from the
others; never average.
