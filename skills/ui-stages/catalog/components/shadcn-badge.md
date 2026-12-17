---
id: shadcn-badge
title: shadcn/ui Badge: a small status label
source: https://ui.shadcn.com/docs/components/badge
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A short status or count next to other content.

## Example
Own summary of the shadcn/ui Badge docs (MIT): a badge or a component that looks like a badge.
```tsx
const badge = "inline-flex items-center rounded-md border border-transparent px-2 py-0.5 text-xs font-medium"
const variants = {
  default: "bg-primary text-primary-foreground",
  secondary: "bg-secondary text-secondary-foreground",
  destructive: "bg-destructive text-destructive-foreground",
  outline: "border-border text-foreground",
}
```

## Adapt to another stack
A span with the same classes; make it a link or button only when it acts.

## Anti-patterns
A badge used as a button; status told by colour only.

## Check
The text is readable at the token contrast pair.
