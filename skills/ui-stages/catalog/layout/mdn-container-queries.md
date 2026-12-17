---
id: mdn-container-queries
title: CSS container queries: size a component by its container, not the viewport
source: https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_containment/Container_queries
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
A card or widget that appears in a main column, a sidebar and a modal at different widths.

## Example
Own summary of the source page, tokens only.
```css
/* own summary of the MDN page */
.card-slot {
  container-type: inline-size;
  container-name: card;
}
.card {
  display: grid;
  gap: var(--space-2);
  padding: calc(var(--space-2) + 1cqi);
}
/* the @container card rule switches .card to two columns; its width threshold is a token build output */
```

## Adapt to another stack
The Tailwind form is `@container` on the parent and `@md:flex-row` on the child. Without support, fall back to a media query on the page layout.

## Anti-patterns
Making the card itself the container (it cannot query its own size); size containment on a container with no explicit size (it collapses); mixing viewport and container rules for one change.

## Check
Moving the card between a wide and a narrow slot changes its arrangement with no media query.
