---
id: nextjs-loading
title: Next.js loading.js: an instant skeleton while a segment streams
source: https://nextjs.org/docs/app/api-reference/file-conventions/loading
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Any segment that fetches data. Put a skeleton that matches the final layout so the page does not jump.

## Example
Own summary of the source page, tokens only.
```tsx
// app/dashboard/loading.tsx (own summary)
export default function Loading() {
  return (
    <div className="grid gap-4 grid-cols-(--card-cols)" aria-busy="true">
      <div className="h-24 rounded-md bg-muted animate-pulse" />
      <div className="h-24 rounded-md bg-muted animate-pulse" />
      <div className="h-24 rounded-md bg-muted animate-pulse" />
    </div>
  )
}
```

## Adapt to another stack
Elsewhere: a Suspense fallback around the outlet, or a router pending state that renders the same skeleton.

## Anti-patterns
A spinner that changes the layout size; expecting loading.tsx to cover slow data read in the layout itself (it sits below the layout); a skeleton with hard-coded sizes.

## Check
The skeleton has the same grid and sizes as the loaded page and uses only tokens.
