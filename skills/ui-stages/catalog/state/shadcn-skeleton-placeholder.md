---
id: shadcn-skeleton-placeholder
title: shadcn/ui Skeleton: placeholder blocks with the content's shape
source: https://ui.shadcn.com/docs/components/skeleton
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Loading views for lists, cards and profiles in a shadcn/ui project.

## Example
Own summary of the source page, tokens only.
```tsx
export function ProjectCardSkeleton() {
  return (
    <Card aria-busy="true">
      <CardHeader>
        <Skeleton className="h-(--size-line) w-(--size-line-short) rounded-full" />
      </CardHeader>
      <CardContent>
        <Skeleton className="h-(--size-line) w-full" />
      </CardContent>
    </Card>
  )
}
```

## Adapt to another stack
Without shadcn: a div with a muted background token and a pulse animation that honours prefers-reduced-motion.

## Anti-patterns
Hard-coded pixel sizes in classes; a skeleton with a different card height; an animation with no reduced-motion rule.

## Check
The skeleton uses size tokens, the same count of rows as the page, and pauses its pulse for reduced motion.
