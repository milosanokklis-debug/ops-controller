---
id: mdn-safe-area-env
title: CSS env(safe-area-inset-*): keep bars clear of notches
source: https://developer.mozilla.org/en-US/docs/Web/CSS/env
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
A fixed bottom navigation or top bar on phones with a notch or a home indicator.

## Example
Own summary of the source page, tokens only.
```css
/* own summary of the MDN env() page; the page needs viewport-fit=cover in the viewport meta tag */
.mobile-nav {
  position: fixed;
  inset: auto 0 0 0;
  padding: var(--space-2) var(--space-4) calc(var(--space-2) + env(safe-area-inset-bottom, 0));
}
```

## Adapt to another stack
Same CSS in every stack. The viewport meta tag is set in the root layout or index.html.

## Anti-patterns
No fallback value in env(); forgetting viewport-fit=cover (insets stay zero); adding the inset to a bar that is not fixed to the edge.

## Check
On a device with a home indicator the nav items clear it and the page bottom is not covered.
