---
id: tailwind-theme-variables
title: Tailwind v4 @theme: theme variables that create utilities
source: https://tailwindcss.com/docs/theme
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Turning `tokens.json` into something Tailwind v4 can use, with no `tailwind.config.js`.

## Example
Own summary of the Tailwind docs: `@theme` defines special CSS variables, and the name decides the utility: `--color-mint-500`
makes `bg-mint-500`, `text-mint-500`, `fill-mint-500`; `--text-xl` makes `text-xl`; `--radius-md` makes `rounded-md`.
`@theme` must be at the top level (not inside a selector or media query). Use `:root` for variables that need no utility.
```css
@import "tailwindcss";
@theme {
  --color-primary-600: oklch(0.52 0.19 250);
  --radius-md: 0.5rem;
}
```

## Adapt to another stack
Put the generated block in `app/globals.css` (or a file it imports). Components then use `bg-primary-600` and `rounded-md`, never literals.

## Anti-patterns
A `tailwind.config.js` beside the CSS tokens. `@theme` nested inside `.dark`.

## Check
Add `class="bg-primary-600"` to a test page and read the computed color, or grep the built CSS for `--color-primary-600`.
