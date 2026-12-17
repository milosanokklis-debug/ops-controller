---
id: wcag-1-4-10-reflow
title: WCAG 2.2 1.4.10 Reflow
source: https://www.w3.org/WAI/WCAG22/Understanding/reflow.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Any page: content must fit 320 CSS px wide without horizontal scroll.

## Example
Own summary of the source, tokens only.
```css
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, var(--col-min)), 1fr)); gap: var(--space-4); }
```

## Adapt to another stack
Fluid grids and wrapping flex; data tables and code may scroll inside their own container.

## Anti-patterns
Fixed widths; viewport-wide min-width; two-axis scroll of the whole page at 390.

## Check
No static rule. Shoot 390 and check that the page has no horizontal scrollbar. Owner: layout.
