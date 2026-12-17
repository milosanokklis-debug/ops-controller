---
id: nextjs-streaming-suspense-skeleton
title: Next.js streaming: Suspense around the slow part with a skeleton fallback
source: https://nextjs.org/docs/app/getting-started/fetching-data
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
One slow query on an otherwise fast page. Prefer it to a page-wide loading.tsx when the rest can show at once.

## Example
Own summary of the source page, tokens only.
```tsx
import { Suspense } from "react"

export default function Page() {
  return (
    <main className="p-(--main-pad)">
      <h1>Projects</h1>
      <Suspense fallback={<ProjectListSkeleton />}>
        <ProjectList />
      </Suspense>
    </main>
  )
}
```

## Adapt to another stack
React 18+ Suspense works in any framework with a Suspense-aware data source (use, lazy, the framework loader). Elsewhere render the skeleton while a query is pending.

## Anti-patterns
A skeleton whose size differs from the loaded list (layout jump); Suspense around the whole page so nothing streams early.

## Check
The fallback is a skeleton with the same grid as the loaded list and aria-busy; content outside the boundary renders immediately.
