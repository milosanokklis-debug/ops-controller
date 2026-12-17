---
id: radius-tailwind-scale
title: Tailwind v4 radius scale from --radius-* variables
source: https://tailwindcss.com/docs/border-radius
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Choosing the corner radius steps.

## Example
Own summary of the Tailwind docs: `rounded-xs` 2px, `sm` 4px, `md` 6px, `lg` 8px, `xl` 12px, `2xl` 16px, `3xl` 24px, `4xl` 32px, plus
`rounded-none` and `rounded-full`. Each reads a `--radius-*` theme variable; add one in `@theme`:
```css
@theme { --radius-5xl: 3rem; }
```

## Adapt to another stack
Generate `--radius-sm/md/lg/xl` from one brief value (sm = 0.5x, md = 1x, lg = 1.5x, xl = 2x).

## Anti-patterns
Mixing `rounded-md` with arbitrary `rounded-[7px]`. Square cards inside round modals.

## Check
Every `rounded-*` class in the diff maps to a token.
