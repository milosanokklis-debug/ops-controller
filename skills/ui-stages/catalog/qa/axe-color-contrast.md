---
id: axe-color-contrast
title: axe rule color-contrast
source: https://dequeuniversity.com/rules/axe/4.10/color-contrast
license: MPL-2.0
copied: false
read_on: 2026-12-17
---

## When to use
Text on any background.

## Example
Own summary of the source, tokens only.
```css
.muted { color: var(--color-fg-muted); background-color: var(--color-bg); }
```

## Adapt to another stack
Fix by a token, then re-run; axe needs a browser for images and gradients.

## Anti-patterns
Gray 400 text on white; text over a photo with no scrim.

## Check
Rule: contrast (static pairs only). Owner: tokens.
