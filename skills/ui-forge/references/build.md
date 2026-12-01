# Build rules

Build in the repo's own stack: its framework, components, styling system and dev server. A new standalone site with
no stack is static HTML, CSS and JS with no build step, no CDN and no third-party runtime code, working from
`file://` (classic `<script defer>`, data inlined, no `fetch()` of local files). No new dependency for what the
platform does.

## Order of work
1. Tokens: the `:root` block from `DESIGN.md` §3 into the repo's token or theme file (or `css/tokens.css`). Every
   colour, type size, spacing step, duration and easing elsewhere is a token; a literal hex outside the tokens is a
   bug (SVG assets with fixed fills excepted).
2. `@font-face` for exactly the spec's families, from `assets/fonts/`, `font-display: swap`.
3. Markup with the real content from §8: semantic landmarks, one `h1`.
4. Layout at 1440 to the wireframes, then 390, then the widths in between.
5. The signature move; give it the most time. Canvas or WebGL: size to its container with devicePixelRatio capped
   at 2, pause off-screen and in a hidden tab, hold a still frame under `prefers-reduced-motion`, keep a designed
   static fallback when the context fails.
6. The motion score from §6, in its order. Nothing that is not in it.
7. Gates, read your own screenshots, fix, repeat. Then `BUILD-NOTES.md`: what you built, each deviation from the
   spec and why, what you would do next.

## Motion recipes (native only)
- Load: one timeline; add `.is-loaded` to `<html>` after fonts are ready; stagger with
  `transition-delay: calc(var(--i) * 70ms)`; transform and opacity only.
- Scroll-linked: `animation-timeline: view()` inside `@supports`, with an IntersectionObserver fallback that toggles
  a class. Reveal on intersection, never on a scroll event alone (the shots jump between stops).
- Mask reveal: `clip-path: inset(100% 0 0 0)` to `inset(0)`, 900-1200 ms, the inner image 1.15 to 1.
- Parallax: one rAF scroll handler sets `--y`; never a listener per element. Never hijack scrolling.
- Easings: `--ease-out: cubic-bezier(.16,1,.3,1)`, `--ease-inout: cubic-bezier(.76,0,.24,1)`. Durations: micro
  150-300 ms, interface 300-500 ms, set-piece 600-1200 ms.
- Page to page: `@view-transition { navigation: auto; }` with one shared `view-transition-name`.

## Quality floor (the critic checks all of it)
- No horizontal scroll at 1440 or 390; text never overflows its box; line length at most 75ch.
- Every interactive element has a visible `:focus-visible` state and is reachable by keyboard.
- Body text at least 4.5:1 against what is really behind it (text over imagery at its brightest point: a scrim in
  the image, not a box behind the text).
- `prefers-reduced-motion: reduce` gives a complete, still, designed page.
- `alt` on images (`alt=""` when decorative), `<html lang>`, a real `<title>`, a meta description.
- Mobile is designed, not collapsed: the signature survives at 390 in some form.
- Fluid from 390 to 2560: edge-anchored elements stay on their edges (clamp(), vw), no dead bands at 1920-2560,
  nothing clipped at 900-1180. `gates.sh` shoots 900, 1100, 1920 and 2560 into `wide/`.
- Zero console errors, zero external requests.

## Things that bite
- `file://`: an external `<use href="sprite.svg#id">` does not load; inline the sprite.
- The shots run on software GL: the first shot is about 2.3 s after load, then 1.3 s per scroll stop. Cap particle
  counts by measured frame time, finish pre-warm within 2 s, settle scroll states within a second.
- States the gates cannot reach (a query state, a receipt): make them reachable by URL (`?demo=receipt`) and shoot
  them with `shoot.mjs` into the round's folder.
- WebGL textures from `file://` images are refused: keep plates as `<img>` or CSS layers under transparent canvases.
- Animated pages: the gates load `?fx=static`; honour it with a deterministic still frame.
- Code samples with URLs go in `<pre>` or `<code>`; `asset-check` skips those.
- `DESIGN.md` beats this file; a definition-of-done line beats a number that cannot meet it. Make the smallest change
  that passes and log it.

## Never
- Open anything under the work folder's `refs/`, or fetch anything from the web.
- Add sections, effects or copy the spec does not have; when it is silent, make the smallest choice and log it.
- Ship an asset outside the manifest. One you need and lack: make it at Tier 0 and add its entry.
