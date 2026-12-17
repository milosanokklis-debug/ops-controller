---
id: shadcn-tailwind-v4-theme-inline
title: shadcn/ui with Tailwind v4: variables at top level plus @theme inline
source: https://ui.shadcn.com/docs/tailwind-v4
license: MIT
copied: true
read_on: 2026-12-17
---

## When to use
Upgrading or creating a Tailwind v4 shadcn project.

## Example
From the shadcn/ui docs (MIT, shadcn): `:root` and `.dark` sit at the top level of the CSS, colors are OKLCH, and
```css
@theme inline {
  --color-background: var(--background);
}
```
maps each name, so utilities and JavaScript (`var(--chart-1)`) read the same variable without an `hsl()` wrapper.

## Adapt to another stack
Do this in `app/globals.css`; charts and canvas code can then read `getComputedStyle(...).getPropertyValue('--chart-1')`.

## Anti-patterns
Wrapping variables in `hsl()` in v4. Leaving `:root` in `@layer base` and mixing both styles.

## Check
`grep -n 'hsl(' app/globals.css` finds none; the page renders in both themes.
