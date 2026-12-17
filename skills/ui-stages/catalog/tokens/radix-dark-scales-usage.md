---
id: radix-dark-scales-usage
title: Radix Colors: light and dark scale files and the .dark class
source: https://www.radix-ui.com/colors/docs/overview/usage
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Using Radix palettes as the source of a themed token set.

## Example
Own summary of the Radix Colors docs: `@radix-ui/colors` has one CSS file per scale (`blue.css`) and one per dark scale
(`blue-dark.css`) defining `--blue-1 .. --blue-12`. Light values apply to `:root`, `.light`; dark values to `.dark`, `.dark-theme`.
Putting `class="dark"` on `<body>` (or a parent) switches the subtree.
```css
@import "@radix-ui/colors/blue.css";
@import "@radix-ui/colors/blue-dark.css";
.button { background-color: var(--blue-4); color: var(--blue-11); border-color: var(--blue-7); }
```

## Adapt to another stack
Import in `app/globals.css`; the same variable name then holds a different value per theme, so components need no `dark:` class for color.

## Anti-patterns
Importing the whole package (large CSS). Using the CDN in production (the docs say prototyping only).

## Check
Toggling `.dark` changes `var(--blue-4)` in the computed style.
