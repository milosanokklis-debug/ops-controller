---
name: ui-change
description: Rules for a small change to an existing UI (a table, a button, a form, a moved or restyled component, a fix to one screen). Reuse the project's tokens and components, shoot before and after at 1440 and 390 with health and accessibility checks, self-check against a short rubric, one fresh review. Loaded by ui-builder. Not for a redesign, a new visual direction or generated art.
---

# ui-change

A small UI change fits into a UI that already exists. It succeeds when nobody can tell where the old screen ends and
the change begins, and nothing around it broke. These rules come first; the design skills loaded next to this one
(polish and motion, interface guidelines, frontend and accessibility engineering, the component library's skill)
fill in the craft.

## 1. Scope
In scope: part of an existing UI - a table, a button, a form, a moved or restyled component, a fix to one screen,
a new screen built only from existing parts.
Out of scope (stop, section 8): a new visual direction, a new palette or typeface, a page or site redesign, a new
illustration or photo, generated images, assets beyond icons from the repo's existing icon set.

## 2. Read before you change anything
- The tokens: CSS custom properties, the Tailwind config or theme, the design-token or theme files. Note the colour,
  spacing, radius, type-scale and shadow tokens the change will use.
- The components next to the change: the same kind of control elsewhere in the app (other tables, buttons, forms,
  dialogs). Match their markup, states, spacing and naming.
- The component library, when the repo has one (a `components.json`, a `components/ui` folder): use its component
  before writing a new one.

## 3. Reuse; add nothing new
- No new colours, fonts, font sizes, radii, shadows or breakpoints: use the tokens. A hard-coded value equal to a
  token is a bug.
- When no token fits, take the nearest one and say so in progress. Add a token only when the handoff asks for it.
- No new UI or icon dependency. Icons come from the set the repo already uses.
- Keep the screen's layout grid, alignment and spacing rhythm.

## 4. Anti-slop
A small change must not pull the screen toward generic defaults. Never introduce, unless the project already uses
it on purpose:
- purple or indigo gradients, blue-to-purple gradients, gradient text, glassmorphism, glow blobs;
- cards for everything, cards inside cards, shadow + radius + hover lift on every box;
- emoji as icons, an arrow after every link, pill tags on everything;
- a tracked ALL-CAPS eyebrow above every heading, numbered labels 01 / 02 / 03 that carry no order;
- fade-and-rise or hover effects on everything, decorative noise, grain or grid overlays;
- placeholder content: lorem ipsum, "Acme", "John Doe", round fake numbers (10k+, 99.9%).
A device earns its place only when it carries real information (a number is a real order, a label a real category).
Before you finish, remove one element you added and ask whether anything was lost.

## 5. States and accessibility
Every control you add or change has all its states, matched to its neighbours: default, hover, focus-visible,
active, disabled, and where they apply loading, empty and error.
- Contrast: body text at least 4.5:1; large text and meaningful UI parts (input borders, icons) at least 3:1, in
  every theme the app has.
- Focus: a visible keyboard focus on every interactive element, in a logical tab order.
- Labels: every input has a label, every icon-only button an accessible name, every image an alt (empty for
  decoration).
- Semantics: a button is a `<button>`, a link an `<a>`, a table a `<table>` with header cells.
- Motion: honour `prefers-reduced-motion`; no motion that is only decoration.
- Touch targets at least 44x44 px at the phone width.

## 6. Shots and health checks
With the Playwright or Chrome DevTools MCP, against the running dev server:
1. Before: each screen the handoff names at 1440x900 and 390x844, before any change, with the health checks of
   item 3 below as the baseline that "new" is measured against.
2. After: the same screens, widths, scroll position and state.
3. Health, read from the browser on each after screen at both widths:
   - console errors and uncaught exceptions: none new;
   - external requests: none new (a font, script or image from a host the app did not use before);
   - overflow: at 390, `document.documentElement.scrollWidth > innerWidth` is false; when true, find the widest
     element and fix it;
   - fonts: every family the changed elements use has loaded (`document.fonts`, status `loaded`);
   - images without alt: none new.
4. Accessibility on the after screens: the contrast of the changed text, a Tab through the changed controls with
   focus visible, the labels in the accessibility tree.
Write one result line per screen and width, in progress and in the PR body.

## 7. Rubric and one review round
Self-check the after shots against five lines, each pass or fail with one sentence of evidence naming a shot:
1. Fit: the change looks as if it was always part of this screen (tokens, spacing, type, alignment).
2. Reuse: no new colour, font, size, dependency or one-off component; the neighbours' patterns followed.
3. States: every state of every changed control exists and matches its neighbours.
4. Accessibility: contrast, focus, labels and semantics pass (section 5).
5. Health: no new console error, external request, overflow or missing font at either width (section 6).
Fix what fails. Then one fresh read-only reviewer gets the diff, the before and after shots and this rubric, and none
of your reasoning. Fix its blockers once. There is no second review round and no design loop: when one round is not
enough, the job is bigger than a small change (section 8).

## 8. When it is not a small change
Stop instead of growing the change when the job turns out to need a new visual direction or palette, a new
typeface, a page or site redesign, generated images or illustration, or a second fix round after the review. Ask,
through the job's question channel, for the job to be re-qualified as `ui-forge` (the large UI kit), with one line
on why. Do not start that work yourself.
