---
id: wcag-2-5-8-target-size-minimum
title: WCAG 2.2 2.5.8 Target Size (Minimum)
source: https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Buttons, links, icon buttons, checkboxes and chips.

## Example
Own summary of the source, tokens only.
```css
button, a.action, input.field { min-width: var(--target-min); min-height: var(--target-min); }
```

## Adapt to another stack
Same rule everywhere: at least 24 by 24 CSS px, or 24 px of spacing around a smaller target. Prefer 44 px on touch.

## Anti-patterns
16 px icon buttons packed edge to edge; inline links exempt only inside a sentence.

## Check
Rule: target-size (a fixed width or height under 24 px on a button, a or input selector). Owner: tokens when a size token is missing, else components.
