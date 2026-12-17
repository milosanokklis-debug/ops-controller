---
id: wcag-2-4-3-focus-order
title: WCAG 2.2 2.4.3 Focus Order
source: https://www.w3.org/WAI/WCAG22/Understanding/focus-order.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Any page whose visual order can differ from the DOM order, and any positive tabindex.

## Example
Own summary of the source, tokens only.
```html
<div tabindex="0">Scrollable region</div>
<button tabindex="-1">Programmatic focus only</button>
```

## Adapt to another stack
Keep DOM order equal to reading order; use tabindex 0 or -1 only.

## Anti-patterns
tabindex greater than 0; CSS order that reshuffles focus; focus left behind a closed panel.

## Check
Rule: tabindex-positive (a tabindex above 0). Owner: components.
