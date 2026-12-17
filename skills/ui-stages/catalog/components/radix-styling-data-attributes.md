---
id: radix-styling-data-attributes
title: Radix styling: data-state and data-disabled hooks
source: https://www.radix-ui.com/primitives/docs/guides/styling
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Whenever a component shows a state that the primitive tracks (open, checked, active).

## Example
Own summary of the Radix Primitives styling guide (MIT): state is exposed as data attributes you target with CSS or Tailwind variants.
```Every state in the matrix maps to one data attribute or pseudo-class.
.item[data-state="checked"] { background: var(--primary); color: var(--primary-foreground); }
.item[data-disabled] { opacity: var(--opacity-disabled); }
```

## Adapt to another stack
tsx

## Anti-patterns
In Tailwind write data-[state=checked]:bg-primary; the selector is the same.

## Check
Mirroring primitive state in your own useState and class names.
