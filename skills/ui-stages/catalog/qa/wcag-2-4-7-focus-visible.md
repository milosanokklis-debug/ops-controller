---
id: wcag-2-4-7-focus-visible
title: WCAG 2.2 2.4.7 Focus Visible
source: https://www.w3.org/WAI/WCAG22/Understanding/focus-visible.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Every focusable element: links, buttons, inputs, custom widgets.

## Example
Own summary of the source, tokens only.
```css
:focus-visible { outline: var(--focus-width) solid var(--color-accent); outline-offset: var(--focus-width); }
```

## Adapt to another stack
One global focus-visible rule, then component overrides that keep a ring of equal strength.

## Anti-patterns
outline: none with no replacement; focus style only on hover; ring colour close to the background.

## Check
Rule: focus-outline-removed (outline none or 0 with no :focus-visible rule). Owner: tokens for the ring token, else qa.
