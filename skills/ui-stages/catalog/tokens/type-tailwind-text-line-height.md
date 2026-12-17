---
id: type-tailwind-text-line-height
title: Tailwind v4 text tokens with paired line-height
source: https://tailwindcss.com/docs/font-size
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Every font size token should carry its line-height.

## Example
Own summary of the Tailwind docs: `--text-*` theme variables create `text-*` utilities; companion variables
`--text-<name>--line-height`, `--text-<name>--letter-spacing` and `--text-<name>--font-weight` bundle defaults. `text-sm/6` sets a line-height per use.
```css
@theme {
  --text-tiny: 0.625rem;
  --text-tiny--line-height: 1.5rem;
}
```

## Adapt to another stack
Add the `--line-height` companion for each generated size; use unitless values (1.5) so they scale.

## Anti-patterns
Setting `leading-*` on every element by hand. Fixed `px` line heights.

## Check
`text-lg` renders with the line-height token, not the browser default.
