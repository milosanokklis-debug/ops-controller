---
id: shadcn-card
title: shadcn/ui Card: header, content, footer on a surface
source: https://ui.shadcn.com/docs/components/card
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A self-contained group of related content.

## Example
Own summary of the shadcn/ui Card docs (MIT): a card with header, content and footer.
```tsx
const card = "flex flex-col gap-6 rounded-xl border border-border bg-card py-6 text-card-foreground shadow-sm"
const header = "grid gap-1.5 px-6"
const content = "px-6"
const footer = "flex items-center px-6"
```

## Adapt to another stack
Same structure with any element; use a heading element for the title.

## Anti-patterns
Cards nested in cards; every item on a page in its own card.

## Check
The title is a real heading; background and text come from the card token pair.
