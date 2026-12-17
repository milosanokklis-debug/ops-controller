---
id: shadcn-avatar
title: shadcn/ui Avatar: an image with a fallback
source: https://ui.shadcn.com/docs/components/avatar
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Representing a user or an organisation.

## Example
Own summary of the shadcn/ui Avatar docs (MIT): an image element with a fallback.
```tsx
const avatar = "relative flex size-8 shrink-0 overflow-hidden rounded-full"
const fallback = "flex size-full items-center justify-center rounded-full bg-muted text-muted-foreground"
```

## Adapt to another stack
An img with alt and an onError swap to initials.

## Anti-patterns
No alt text; a broken image icon left visible.

## Check
With a bad src the initials show; alt names the person.
