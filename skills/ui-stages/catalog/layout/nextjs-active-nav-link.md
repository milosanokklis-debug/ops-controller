---
id: nextjs-active-nav-link
title: Next.js useSelectedLayoutSegment: mark the active nav link
source: https://nextjs.org/docs/app/api-reference/functions/use-selected-layout-segment
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Sidebar, tab or top navigation inside a layout that must show the current section.

## Example
Own summary of the source page, tokens only.
```tsx
'use client'
import Link from 'next/link'
import { useSelectedLayoutSegment } from 'next/navigation'

export function NavLink({ slug, children }: { slug: string; children: React.ReactNode }) {
  const active = useSelectedLayoutSegment() === slug
  return (
    <Link
      href={`/${slug}`}
      aria-current={active ? 'page' : undefined}
      className="rounded-md px-3 py-2 aria-[current=page]:bg-primary aria-[current=page]:text-primary-foreground"
    >
      {children}
    </Link>
  )
}
```

## Adapt to another stack
Other routers expose an active-link helper (NavLink in React Router); keep the aria-current attribute and style from it.

## Anti-patterns
Reading the pathname in a server layout; styling active state with a class only (no aria-current); matching by string prefix.

## Check
The current section's link has aria-current=page and the layout itself stays a server component.
