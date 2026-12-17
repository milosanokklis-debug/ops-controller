---
id: cwv-font-loading
title: Web font loading
source: https://web.dev/articles/font-best-practices
license: CC-BY-4.0
copied: false
read_on: 2026-12-17
---

## When to use
Pages with a custom brand font.

## Example
Own summary of the source, tokens only.
```css
@font-face { font-family: var(--font-brand); src: url('brand.woff2') format('woff2'); font-display: swap; }
```

## Adapt to another stack
Preload the one critical font, use font-display swap or optional, and match fallback metrics.

## Anti-patterns
Four weights loaded for one heading; no font-display; invisible text during load.

## Check
No static rule. Check @font-face for font-display and a preload link. Owner: tokens.
