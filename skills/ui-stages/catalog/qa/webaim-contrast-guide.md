---
id: webaim-contrast-guide
title: WebAIM contrast and color
source: https://webaim.org/articles/contrast/
license: all-rights-reserved
copied: false
read_on: 2026-12-17
---

## When to use
Judging a colour pair by hand and choosing fixes.

## Example
Own summary of the source, tokens only.
```css
:root { --color-fg: #1a1a1a; --color-bg: #ffffff; }
```

## Adapt to another stack
Ratio = (lighter + 0.05) / (darker + 0.05) on relative luminance; the checker implements it. Described, not copied.

## Anti-patterns
Judging by eye; checking only the default state; ignoring hover and disabled.

## Check
Rule: contrast. Owner: tokens.
