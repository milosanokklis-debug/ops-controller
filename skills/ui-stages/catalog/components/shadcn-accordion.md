---
id: shadcn-accordion
title: shadcn/ui Accordion: stacked headings that expand
source: https://ui.shadcn.com/docs/components/accordion
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Long content split by headings, such as FAQs.

## Example
Own summary of the shadcn/ui Accordion docs (MIT): vertically stacked interactive headings that each reveal a section.
```tsx
const trigger = "flex flex-1 items-center justify-between py-4 text-sm font-medium transition-all hover:underline focus-visible:ring-2 focus-visible:ring-ring [&[data-state=open]>svg]:rotate-180"
const item = "border-b border-border"
```

## Adapt to another stack
Native details and summary elements give the same behaviour.

## Anti-patterns
Hiding content users must see; headings that are not buttons.

## Check
Enter or Space toggles; aria-expanded matches the visible state.
