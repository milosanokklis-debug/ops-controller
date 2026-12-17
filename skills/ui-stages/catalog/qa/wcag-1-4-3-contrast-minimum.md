---
id: wcag-1-4-3-contrast-minimum
title: WCAG 2.2 1.4.3 Contrast (Minimum)
source: https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
All text over a flat colour: 4.5 to 1 for body text, 3 to 1 for large text.

## Example
Own summary of the source, tokens only.
```css
.card { color: var(--color-fg); background-color: var(--color-bg); }
```

## Adapt to another stack
Compute the ratio from the two resolved colours; fix by moving a token, never by one-off overrides.

## Anti-patterns
Grey placeholder text; text on images with no scrim; disabled-looking links.

## Check
Rule: contrast (a color and background pair in one rule under 4.5 to 1, resolved through tokens.css). Owner: tokens.
