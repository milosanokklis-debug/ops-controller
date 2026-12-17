---
id: shadcn-button
title: shadcn/ui Button: variants, sizes and the state matrix
source: https://ui.shadcn.com/docs/components/button
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Every clickable action. One Button owns all variants, so no screen restyles a button by hand.

## Example
Own summary of the shadcn/ui Button docs (MIT): a button with a variant axis (such as default, secondary, outline, ghost) and a size axis. Our adaptation maps each variant to semantic token classes.
```tsx
const variants = {
  default: "bg-primary text-primary-foreground hover:bg-primary/90",
  secondary: "bg-secondary text-secondary-foreground hover:bg-secondary/80",
  outline: "border border-border bg-background hover:bg-accent hover:text-accent-foreground",
  ghost: "hover:bg-accent hover:text-accent-foreground",
  destructive: "bg-destructive text-destructive-foreground hover:bg-destructive/90",
}
const base = "inline-flex items-center gap-2 rounded-md px-4 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:pointer-events-none disabled:opacity-50"
```

## Adapt to another stack
With another UI library keep the same two axes (variant, size) and the same token classes; only the element changes.

## Anti-patterns
A one-off button colour in a screen file; a variant that has no hover, focus-visible, active or disabled style.

## Check
Each variant has a cell for default, hover, focus-visible, active and disabled in the matrix, and check-source prints ok.
