---
id: mdn-auto-fit-card-grid
title: CSS repeat(auto-fit, minmax()): a card grid with no breakpoints
source: https://developer.mozilla.org/en-US/docs/Web/CSS/repeat
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
Dashboards, galleries and lists of cards where the count of columns should follow the space.

## Example
Own summary of the source page, tokens only.
```css
/* own summary of the MDN repeat() page */
.cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(100%, var(--size-card-min)), 1fr));
  gap: var(--space-4);
}
```

## Adapt to another stack
Tailwind: `grid grid-cols-[repeat(auto-fit,minmax(...))]` as a theme utility, or grid-cols-1 with sm and lg steps. Flex wrap is the fallback.

## Anti-patterns
Fixed column counts with many media queries; a minimum wider than the screen (use min(100%, ...)); auto-fill when the last row should stretch.

## Check
Resize from 1440 to 390: columns drop from four to one with no overflow.
