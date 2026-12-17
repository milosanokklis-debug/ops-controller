---
id: wcag-1-4-13-content-on-hover-or-focus
title: WCAG 2.2 1.4.13 Content on Hover or Focus
source: https://www.w3.org/WAI/WCAG22/Understanding/content-on-hover-or-focus.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Tooltips, popovers and hover menus.

## Example
Own summary of the source, tokens only.
```tsx
<button aria-describedby="tip">Help</button>
<div id="tip" role="tooltip">Shown on hover and focus, closes on Escape.</div>
```

## Adapt to another stack
Content that appears on hover or focus is dismissible with Escape, hoverable and persistent.

## Anti-patterns
A tooltip that vanishes when the pointer moves onto it; hover-only information.

## Check
No static rule. Hover and focus each trigger, then press Escape. Owner: components.
