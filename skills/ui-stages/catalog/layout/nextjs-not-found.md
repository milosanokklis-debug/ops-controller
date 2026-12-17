---
id: nextjs-not-found
title: Next.js not-found.js: a 404 view for notFound() and unmatched URLs
source: https://nextjs.org/docs/app/api-reference/file-conventions/not-found
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Dynamic routes that may miss (a missing id) and the app-wide 404.

## Example
Own summary of the source page, tokens only.
```tsx
// app/not-found.tsx (own summary)
import Link from 'next/link'

export default function NotFound() {
  return (
    <div className="grid place-items-center gap-2 p-6">
      <h2 className="text-lg">Not found</h2>
      <Link className="text-primary underline" href="/">Return home</Link>
    </div>
  )
}
```

## Adapt to another stack
Elsewhere: a catch-all route (path `*`) that renders the same view with a 404 status.

## Anti-patterns
A 404 page with no way back; interactive client code in the root not-found (it ships with every page); only a global 404 when each section needs its own.

## Check
The page has a link home and the not-found rows exist in design/routes.md for every dynamic route.
