---
id: shadcn-alert
title: shadcn/ui Alert: a callout for attention
source: https://ui.shadcn.com/docs/components/alert
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A persistent message in the page flow: a warning, a failed save.

## Example
Own summary of the shadcn/ui Alert docs (MIT): a callout for user attention with an icon, title and description.
```tsx
const alert = "relative grid w-full gap-1 rounded-lg border border-border bg-card px-4 py-3 text-sm text-card-foreground"
const destructive = "border-destructive/50 text-destructive"
```

## Adapt to another stack
A div with role=alert (urgent) or role=status (polite) and the same classes.

## Anti-patterns
Colour as the only signal; role alert on a static notice that was there on load.

## Check
The icon plus title carries the meaning without colour.
