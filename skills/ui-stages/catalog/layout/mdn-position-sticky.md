---
id: mdn-position-sticky
title: CSS position: sticky for headers and rail sidebars
source: https://developer.mozilla.org/en-US/docs/Web/CSS/position
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
A page header that stays in view, a table header, or a side rail next to long content.

## Example
Own summary of the source page, tokens only.
```css
/* own summary of the MDN page */
.page-header {
  position: sticky;
  top: 0;
  z-index: var(--z-sticky);
  background: var(--color-bg);
  border-bottom: var(--border-width) solid var(--color-border);
}
```

## Adapt to another stack
Tailwind: `sticky top-0`. Where a scroll container with overflow clips it, move the overflow up or the header out.

## Anti-patterns
Sticky with no top value (it acts relative); an overflow hidden ancestor that makes it stick to the wrong box; a stack of sticky items with the same z-index.

## Check
Scroll the page: the header stays and nothing slides under it without a background.
