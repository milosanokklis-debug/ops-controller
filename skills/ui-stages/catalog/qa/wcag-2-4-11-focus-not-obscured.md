---
id: wcag-2-4-11-focus-not-obscured
title: WCAG 2.2 2.4.11 Focus Not Obscured (Minimum)
source: https://www.w3.org/WAI/WCAG22/Understanding/focus-not-obscured-minimum.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Pages with a sticky header, footer, cookie bar or chat widget.

## Example
Own summary of the source, tokens only.
```css
html { scroll-padding-block: var(--header-height) var(--space-4); }
:target { scroll-margin-block-start: var(--header-height); }
```

## Adapt to another stack
Any framework: reserve scroll padding for each fixed bar so a focused control is never fully hidden.

## Anti-patterns
A sticky bar that covers the focused link; a modal with no focus move; z-index wars.

## Check
No static rule. Tab through the page at 1440 and 390 and confirm each focus ring is visible. Owner: layout.
