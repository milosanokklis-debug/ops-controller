---
id: shadcn-skeleton
title: shadcn/ui Skeleton: a loading placeholder
source: https://ui.shadcn.com/docs/components/skeleton
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Content that takes more than about one second to load.

## Example
Own summary of the shadcn/ui Skeleton docs (MIT): a placeholder shown while content is loading.
```tsx
const skeleton = "animate-pulse rounded-md bg-accent motion-reduce:animate-none"
```

## Adapt to another stack
Any element with the same classes and aria-busy on the region.

## Anti-patterns
A spinner where the layout is known; skeletons of a different size than the content.

## Check
No layout jump when real content replaces it; motion stops with reduced motion.
