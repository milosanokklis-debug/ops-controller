---
id: nextjs-layout-file
title: Next.js layout.js: children, params and what a layout cannot read
source: https://nextjs.org/docs/app/api-reference/file-conventions/layout
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Writing or reviewing a layout. It is the outermost component of a segment and wraps template, error, loading, not-found and page.

## Example
Own summary of the source page, tokens only.
```tsx
// own summary of the Next.js layout.js reference
export default async function Layout({ children, params }: {
  children: React.ReactNode
  params: Promise<{ team: string }>
}) {
  const { team } = await params
  return (
    <section className="grid gap-4 p-4">
      <h1 className="text-lg">{team}</h1>
      <main>{children}</main>
    </section>
  )
}
```

## Adapt to another stack
Other frameworks give a layout its route params the same way; the rule to keep is that a layout cannot see the URL below it, so active-link state lives in a small client component.

## Anti-patterns
Reading searchParams or the pathname in a layout (they go stale); passing data from layout to child through props (fetch it again, deduped); hand-writing head tags instead of the metadata API.

## Check
The layout renders its children once and only its own client children read the pathname or segment.
