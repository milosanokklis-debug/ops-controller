---
id: wcag-1-4-11-non-text-contrast
title: WCAG 2.2 1.4.11 Non-text Contrast
source: https://www.w3.org/WAI/WCAG22/Understanding/non-text-contrast.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Input borders, focus rings, icons, chart marks, toggles.

## Example
Own summary of the source, tokens only.
```css
input.field { border: var(--border-width) solid var(--color-border-strong); }
```

## Adapt to another stack
Each UI boundary and graphic that carries meaning needs 3 to 1 against its neighbour in every state and theme.

## Anti-patterns
A pale 1 px grey input border; a focus ring close to the page colour; a chart line distinguished by hue alone.

## Check
Rule: contrast covers text pairs only; measure border and icon pairs with the browser shots. Owner: tokens.
