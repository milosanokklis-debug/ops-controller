---
id: nextjs-error-file-error-boundary
title: Next.js error.tsx: a route-segment error boundary with retry
source: https://nextjs.org/docs/app/api-reference/file-conventions/error
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Every route that loads data. global-error.tsx covers the root layout.

## Example
Own summary of the source page, tokens only.
```tsx
"use client"

export default function Error({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => { report(error) }, [error])
  return (
    <div role="alert" className="grid gap-(--space-3) p-(--space-6)">
      <h2>Something went wrong</h2>
      <button onClick={() => retry()}>Try again</button>
    </div>
  )
}
```

## Adapt to another stack
Other routers have errorElement (React Router) or +error.svelte. Keep one per route group plus a global one.

## Anti-patterns
Expecting error.tsx to catch errors in the layout beside it; showing error.message from a server error (digest only); no retry.

## Check
Every route has an error file or an ancestor one; production shows a generic message and logs the digest.
