---
id: dtcg-token-types
title: DTCG token types and their $value shapes
source: https://www.designtokens.org/tr/drafts/format/
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Writing `design/tokens.json`. Use it to pick the `$type` of each token and the exact `$value` shape. Alias questions: see dtcg-aliases.

## Example
In the draft, a token is an object with `$value` and `$type`. The value shape depends on the type (own summary):
- `color`: an object with `colorSpace` and `components` (optionally `alpha`, `hex`).
- `dimension`: `{ "value": 16, "unit": "px" }`, unit `px` or `rem`.
- `duration`: `{ "value": 200, "unit": "ms" }`, unit `ms` or `s`.
- `cubicBezier`: four numbers `[x1, y1, x2, y2]`; x values stay in 0..1.
- `fontFamily`: one string or an array of strings. `fontWeight`: a number 1..1000 or a named alias such as `bold`.
A tool must not guess a missing type from the value.

## Adapt to another stack
The draft moves fast: older files use plain strings (`"16px"`, `"oklch(0.5 0.1 250)"`). `scripts/ui_tokens.py` writes the string form because Tailwind `@theme` wants CSS text; keep one form per file and say which in STAGES.md. In Next.js nothing changes: the file is read by the build script, not at runtime.

## Anti-patterns
A token with `$value` and no `$type`. Mixing string and object forms in one file. Numbers without a unit for dimensions.

## Check
`python3 scripts/ui_tokens.py check design/tokens.json` reports every token missing `$value` or `$type`.
