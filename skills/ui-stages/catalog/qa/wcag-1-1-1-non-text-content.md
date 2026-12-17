---
id: wcag-1-1-1-non-text-content
title: WCAG 2.2 1.1.1 Non-text Content
source: https://www.w3.org/WAI/WCAG22/Understanding/non-text-content.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Every img, svg, icon button and canvas.

## Example
Own summary of the source, tokens only.
```html
<img src="logo.svg" alt="Acme Ledger" width="120" height="40">
<img src="divider.svg" alt="">
```

## Adapt to another stack
Informative images get short alt text; decorative ones get alt empty, never a missing attribute.

## Anti-patterns
alt="image"; filename as alt; no alt attribute; text baked into pictures.

## Check
Rule: img-alt (an img with no alt attribute). Owner: qa fixes it, content stays with the owner of the copy.
