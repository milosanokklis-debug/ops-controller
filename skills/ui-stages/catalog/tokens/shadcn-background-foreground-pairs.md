---
id: shadcn-background-foreground-pairs
title: shadcn/ui background and foreground token pairs
source: https://ui.shadcn.com/docs/theming
license: MIT
copied: true
read_on: 2026-12-17
---

## When to use
Defining a new surface (card, popover, warning): decide its text color at the same time.

## Example
From the shadcn/ui docs (MIT, shadcn): the base name is the surface and the `-foreground` name is the text or icon color on it; the
word background is dropped from the base name.
```html
<div className="bg-primary text-primary-foreground">Hello</div>
```

## Adapt to another stack
Each pair is also a contrast pair: list it under `$extensions.ui-tokens.pairs` so `check` tests it in light and dark (see contrast-wcag-text-4-5).

## Anti-patterns
Text on a colored surface using `text-foreground`; its contrast was never measured.

## Check
Every `bg-X` class in the repo has a matching `text-X-foreground` neighbour, or a reason.
