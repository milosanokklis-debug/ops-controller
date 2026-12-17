---
id: contrast-wcag-text-4-5
title: Contrast pair for text: 4.5:1 (3:1 large) and the ratio formula
source: https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Every foreground/background pair in the tokens: text on background, on surface, primary-foreground on primary, muted text.

## Example
Own summary of WCAG 2.2 SC 1.4.3 (AA): text needs a contrast ratio of at least 4.5:1; large text (18pt, or 14pt bold, about 24px or 18.5px)
needs 3:1. The result is not rounded: 4.499 fails. Relative luminance is L = 0.2126 R + 0.7152 G + 0.0722 B on linearised sRGB
(c/12.92 if c <= 0.04045 else ((c+0.055)/1.055)^2.4). Ratio = (lighter L + 0.05) / (darker L + 0.05), 1:1 to 21:1. Inactive controls, decoration and logotypes are exempt.

## Adapt to another stack
Compute it in the token build (`ui_tokens.py check`), not in the browser; choose lightness steps by computed ratio.

## Anti-patterns
Rounding to 4.5. Checking light only. Using `muted-foreground` at 3:1 for small text.

## Check
`python3 scripts/ui_tokens.py check design/tokens.json` exits 0 with every pair at or above 4.5.
