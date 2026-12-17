---
id: style-dictionary-css-variables
title: Style Dictionary css/variables format and its selector
source: https://styledictionary.com/reference/hooks/formats/predefined/
license: Apache-2.0
copied: true
read_on: 2026-12-17
---

## When to use
The output must be plain CSS custom properties, and a dark theme needs another selector.

## Example
From the Style Dictionary docs (Apache-2.0, Amazon.com, Inc.): output looks like
```css
:root {
  --color-background-base: #f0f0f0;
  --color-background-alt: #eeeeee;
}
```
Options: `selector` (string or array of strings, the first is the outer layer) and `outputReferences`
(default `false`; `true` keeps `var(--other)` where a token was an alias).

## Adapt to another stack
Run two `files` entries: `tokens.css` with `selector: ":root"` and `tokens-dark.css` with `selector: ".dark"`, then `@import` both in `app/globals.css`. Add a `@theme inline` block so Tailwind sees the names (see tailwind-theme-inline).

## Anti-patterns
`outputReferences` left false, so every alias is flattened and a palette change misses its users.

## Check
`grep -- '--color-' tokens.css` lists each semantic name once per theme selector.
