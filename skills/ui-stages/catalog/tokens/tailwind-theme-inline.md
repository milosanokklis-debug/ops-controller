---
id: tailwind-theme-inline
title: Tailwind v4 @theme inline for variables that point at variables
source: https://tailwindcss.com/docs/theme
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Semantic names (`--background`) change per theme in `:root` and `.dark`; the utilities must follow the change.

## Example
Own summary: with plain `@theme`, a variable that references another variable can resolve in the wrong place. With `@theme inline`
the utility uses the value directly, e.g. `--font-sans: var(--font-inter)` gives `.font-sans { font-family: var(--font-inter) }`.
```css
:root { --background: oklch(0.98 0.01 250); }
.dark { --background: oklch(0.15 0.01 250); }
@theme inline { --color-background: var(--background); }
```
`bg-background` now flips with the `.dark` class.

## Adapt to another stack
This is the shape shadcn/ui uses. In Next.js put all three blocks in `app/globals.css`.

## Anti-patterns
Putting `var(--background)` in a plain `@theme` and finding the dark value never applies.

## Check
Toggle `.dark` on `<html>` and check the body background changes.
