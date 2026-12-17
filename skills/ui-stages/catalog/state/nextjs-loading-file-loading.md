---
id: nextjs-loading-file-loading
title: Next.js loading.tsx: the route-level loading state
source: https://nextjs.org/docs/app/api-reference/file-conventions/loading
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Every route that fetches data. It does not cover a layout that fetches in the same segment.

## Example
Own summary of the source page, tokens only.
```tsx
// app/projects/loading.tsx (own summary)
export default function Loading() {
  return (
    <div role="status" aria-busy="true" className="grid gap-(--space-3)">
      <span className="sr-only">Loading projects</span>
      <ProjectListSkeleton />
    </div>
  )
}
```

## Adapt to another stack
Other routers: render the same skeleton from the pending state of the navigation (a router pending flag or a suspense route).

## Anti-patterns
Loading UI that is a bare spinner with different height; uncached data in the layout expecting loading.tsx to cover it.

## Check
Every route with a fetch has a loading file or boundary; the loading view uses tokens only and announces itself with role status.
