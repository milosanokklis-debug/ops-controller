---
id: wcag-2-2-2-pause-stop-hide
title: WCAG 2.2 2.2.2 Pause, Stop, Hide
source: https://www.w3.org/WAI/WCAG22/Understanding/pause-stop-hide.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Carousels, tickers, autoplay video and looping animation over five seconds.

## Example
Own summary of the source, tokens only.
```tsx
<button type="button" aria-pressed={paused} onClick={toggle}>{paused ? "Play" : "Pause"} carousel</button>
```

## Adapt to another stack
Give a visible pause control, and stop loops under prefers-reduced-motion.

## Anti-patterns
Autoplay carousel with no control; looping background video with no still.

## Check
Rule: reduced-motion covers CSS motion; look for autoplay in the markup by hand. Owner: components.
