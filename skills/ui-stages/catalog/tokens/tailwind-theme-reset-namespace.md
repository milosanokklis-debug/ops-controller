---
id: tailwind-theme-reset-namespace
title: Tailwind v4 theme: reset a namespace with --color-*: initial
source: https://tailwindcss.com/docs/theme
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
The design system must be the only source of color, so `bg-red-500` should not exist.

## Example
Own summary: setting a namespace to `initial` removes the defaults of that namespace: `--color-*: initial;` removes
`bg-red-500` and the rest of the default palette; `--*: initial;` removes every default theme variable.
```css
@theme {
  --color-*: initial;
  --color-primary-600: oklch(0.52 0.19 250);
}
```

## Adapt to another stack
Reset only the namespaces you generate (`--color-*`, `--shadow-*`); keep the defaults for the rest until a token covers them.

## Anti-patterns
`--*: initial` with a partial token set: breakpoints and spacing vanish too.

## Check
A search for `bg-red-500` in the repo's classes fails the build or renders nothing.
