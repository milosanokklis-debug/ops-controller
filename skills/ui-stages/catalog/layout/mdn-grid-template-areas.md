---
id: mdn-grid-template-areas
title: CSS grid-template-areas: name the regions of a page shell
source: https://developer.mozilla.org/en-US/docs/Web/CSS/CSS_grid_layout/Grid_template_areas
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
A header, sidebar, main and footer shell that reorders between mobile and desktop.

## Example
Own summary of the source page, tokens only.
```css
/* own summary of the MDN page */
.shell {
  display: grid;
  min-height: 100vh;
  grid-template-columns: var(--shell-cols);
  grid-template-areas:
    "head head"
    "side main"
    "foot foot";
}
.head { grid-area: head; }
.side { grid-area: side; }
.main { grid-area: main; }
.foot { grid-area: foot; }
/* below the md breakpoint, redefine only grid-template-areas as one column */
```

## Adapt to another stack
Flexbox can do one axis. For areas in a framework, keep the names in a class per region and the strings in one place.

## Anti-patterns
Rows with different cell counts (the grid is dropped); L-shaped areas; redefining area names inside every media query.

## Check
Each region name appears once in the strings, and the shell redraws at 390 wide.
