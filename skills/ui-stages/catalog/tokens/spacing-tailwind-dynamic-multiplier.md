---
id: spacing-tailwind-dynamic-multiplier
title: Tailwind v4 spacing: one --spacing variable, any multiple
source: https://tailwindcss.com/blog/tailwindcss-v4
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
A 4px (or 8px) grid as a single token.

## Example
Own summary of the Tailwind v4 announcement: spacing utilities (`px-*`, `mt-*`, `w-*`, `h-*`) derive from `--spacing`
(default 0.25rem). Any multiple works, `mt-8` is `calc(var(--spacing) * 8)`.
```css
@theme { --spacing: 0.25rem; }
```
For an 8px grid set `--spacing: 0.5rem`.

## Adapt to another stack
Put one `spacing.base` token in `tokens.json` and emit `--spacing`. Components use the number scale (`p-4`).

## Anti-patterns
Arbitrary `p-[13px]` values. A custom scale list when one multiplier does.

## Check
`p-4` computes to 4 x the base in the browser.
