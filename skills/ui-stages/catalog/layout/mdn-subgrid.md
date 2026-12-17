---
id: mdn-subgrid
title: CSS subgrid: nested grids share the parent's tracks
source: https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_grid_layout/Subgrid
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
Cards in a grid whose titles, bodies and footers must line up across cards; forms with labels in a shared column.

## Example
Own summary of the source page, tokens only.
```css
/* own summary of the MDN page */
.cards {
  display: grid;
  grid-template-columns: repeat(var(--card-count), 1fr);
  gap: var(--space-4);
}
.card {
  display: grid;
  grid-row: span 3;
  grid-template-rows: subgrid;
  gap: var(--space-2);
}
```

## Adapt to another stack
Tailwind has grid-cols-subgrid and grid-rows-subgrid. Where subgrid is missing, fix the row heights with a shared token.

## Anti-patterns
Subgrid on an item that does not span the tracks; repeating the gap value in the child; row count that differs from the span.

## Check
Titles and buttons line up across all cards when one card has longer text.
