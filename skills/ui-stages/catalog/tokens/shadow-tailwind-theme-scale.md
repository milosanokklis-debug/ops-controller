---
id: shadow-tailwind-theme-scale
title: Tailwind v4 shadow tokens: --shadow-* and --inset-shadow-*
source: https://tailwindcss.com/docs/box-shadow
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Wiring generated shadow tokens to utilities.

## Example
Own summary of the Tailwind docs: `shadow-2xs`, `xs`, `sm`, `md`, `lg`, `xl`, `2xl` each set `box-shadow` from a `--shadow-*` theme
variable, so redefining the variable changes every use. `inset-shadow-*` works the same with `--inset-shadow-*`. `shadow-<color>` sets
`--tw-shadow-color`, which tints the shadow.
```css
@theme { --shadow-md: 0 4px 8px 0 oklch(0 0 0 / 0.12); }
```

## Adapt to another stack
Emit only the levels the UI uses; components say `shadow-md`, never a literal `box-shadow`.

## Anti-patterns
`shadow-[0_4px_8px_rgba(0,0,0,.1)]` in components.

## Check
A search for `box-shadow:` outside tokens finds none.
