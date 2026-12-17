---
id: dark-tailwind-custom-variant
title: Dark mode in Tailwind v4: @custom-variant for .dark or data-theme
source: https://tailwindcss.com/docs/dark-mode
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
The user can pick a theme in the UI, not only follow the OS.

## Example
Own summary of the Tailwind docs: `dark:` uses `prefers-color-scheme` by default. To control it yourself override the variant:
```css
@import "tailwindcss";
@custom-variant dark (&:where(.dark, .dark *));
```
or, for an attribute, `@custom-variant dark (&:where([data-theme=dark], [data-theme=dark] *));`. The docs suggest a small inline
`<head>` script that sets the class from `localStorage.theme` or the OS to avoid a flash of the wrong theme.

## Adapt to another stack
With semantic variables (`--background`) you seldom need `dark:` at all; the variant is for the few non-token cases. In Next.js use next-themes (see dark-next-themes-provider).

## Anti-patterns
Defining `.dark` and `[data-theme=dark]` selectors in different files for the same tokens. A theme script that runs after paint.

## Check
Reload with `theme=dark` stored: the first paint is already dark.
