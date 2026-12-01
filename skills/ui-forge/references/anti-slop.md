# Anti-slop

Models drift to the average of what they have seen; banning one default moves them to the next. Each ban comes with
what to do instead, and an explicit spec overrides a ban (if `DESIGN.md` says cream and a serif because the subject
needs it, do that on purpose).

## First-order defaults (never, unless the spec says so in writing)
- Inter, Roboto, Arial or system-ui as the brand face → the family the spec names; check `fontsDeclaredNotLoaded` is
  empty in `report.json`.
- Purple or indigo gradients, gradient text, glassmorphism cards, glow blobs → one dominant colour, one or two sharp
  accents, each with a fixed job.
- Centred hero, subhead, two buttons, three feature cards, logo strip, testimonial, CTA band → section order comes
  from the content; compare two ASCII wireframes before choosing.
- Cards for everything, cards in cards, shadow + radius + hover lift on each → containers only where something is
  interactive or separable; prefer rules, space and type.
- Emoji as icons → SVG drawn on one grid with one stroke.

## Second-order defaults (what you reach for once the first list is banned)
- Cream background, serif display, one italic word, terracotta accent.
- Near-black with an acid green accent and mono micro-labels.
- The "other safe font" of the season.
- Dark mode by default with no reason from the subject.

## Template tells
- A tracked all-caps eyebrow above every heading; numbered labels 01 / 02 / 03 where order means nothing.
- "A · B · C" meta strings, pill tags on everything, an arrow after every link.
- A hero made of three big statistics; fade-and-rise on every section; hover effects on everything.
- Lorem ipsum, "Acme", "John Doe", round fake numbers (10k+, 99.9%).
- Noise, grain or grid overlays that do nothing; coloured rectangles faking an image-led layout (make the real asset
  or design without it).

A structural device earns its place only when it carries real information: a number is a real sequence, a label a
real category, an arrow a real navigation.

## Before you finish
1. Name the one thing someone will remember. If you cannot, there is no signature.
2. Squint at the 1440 screenshot: one clear focal point per screen?
3. Delete one element, then ask whether anything was lost.
4. Would this layout work unchanged for another company in another sector? Then it is a template.
