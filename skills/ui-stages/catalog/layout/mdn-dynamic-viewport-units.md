---
id: mdn-dynamic-viewport-units
title: CSS dvh, svh and lvh: full-height sections on mobile
source: https://developer.mozilla.org/en-US/docs/Web/CSS/length
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
A shell or hero that must fill the screen on phones without sitting under the address bar.

## Example
Own summary of the source page, tokens only.
```css
/* own summary of the MDN length page */
.shell {
  min-height: 100vh;
  min-height: 100dvh;
}
.hero {
  min-height: 100svh;
  padding: var(--space-6);
}
```

## Adapt to another stack
Tailwind has h-dvh, h-svh and h-lvh. Older browsers use the vh line only.

## Anti-patterns
Only 100vh (content hides behind the address bar); dvh on elements that animate while scrolling (layout shifts); fixed heights instead of min-height.

## Check
At 390 by 844 the bottom bar is fully visible with the browser bars both shown and hidden.
