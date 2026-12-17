---
id: radius-shadcn-calc-from-base
title: shadcn/ui radius: one --radius, others calc() from it
source: https://ui.shadcn.com/docs/theming
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A single dial for how round the whole UI is.

## Example
Own summary of the shadcn/ui docs (MIT); the snippet is our adaptation: `--radius` is the theme's base corner radius (default neutral theme `0.625rem`); the
smaller and larger steps are `calc()` offsets of it, so changing `--radius` moves the whole scale.
```css
:root { --radius: 0.625rem; }
@theme inline { --radius-md: calc(var(--radius) - 2px); --radius-lg: var(--radius); }
```

## Adapt to another stack
Same in Tailwind v4: `@theme inline` so the utilities keep `calc(var(--radius) ...)`.

## Anti-patterns
Several unrelated radius numbers across components.

## Check
Editing `--radius` alone changes sm, md and lg.
