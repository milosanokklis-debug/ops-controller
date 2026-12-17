---
id: nextjs-error
title: Next.js error.js: a client error boundary per segment with retry
source: https://nextjs.org/docs/app/api-reference/file-conventions/error
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Every route that loads data. Put the boundary at the level where the rest of the shell can stay usable.

## Example
Own summary of the source page, tokens only.
```tsx
'use client'
// app/dashboard/error.tsx (own summary)
export default function Error({ error, retry }: { error: unknown; retry: () => void }) {
  return (
    <div role="alert" className="grid gap-2 rounded-md border border-destructive p-4">
      <h2 className="text-lg">Something went wrong</h2>
      <button className="bg-primary text-primary-foreground rounded-md px-4 py-2" onClick={() => retry()}>
        Try again
      </button>
    </div>
  )
}
```

## Adapt to another stack
Other stacks: an error boundary component or the router's errorElement. Keep the retry button and the message region.

## Anti-patterns
Showing the raw error message to users (server errors arrive with a digest instead); one boundary at the root only; global-error without its own html and body.

## Check
A thrown error in one segment shows the fallback while the sidebar and top bar still work.
