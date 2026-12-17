---
id: radix-aliasing-semantic
title: Radix Colors aliasing: accent and neutral names over scales
source: https://www.radix-ui.com/colors/docs/overview/aliasing
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
A brand color may change, or a product has two themes.

## Example
Own summary of the Radix Colors docs, plus their example:
```css
:root {
  --accent-1: var(--blue-1);
  --accent-9: var(--blue-9);
  --neutral-1: var(--gray-1);
  --neutral-12: var(--gray-12);
}
```
Components read `var(--accent-9)`. One scale can have several aliases (yellow as warning and pending). Aliases can be remapped under `.dark`.

## Adapt to another stack
This is the CSS twin of DTCG aliases (see dtcg-aliases): keep `palette.*` raw and `color.*` semantic.

## Anti-patterns
Components that name a hue (`--blue-9`), so a rebrand edits every file.

## Check
A search for hue names in component files finds none.
