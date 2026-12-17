---
id: nextjs-url-search-params-page-prop
title: Next.js page searchParams: filter and page on the server
source: https://nextjs.org/docs/app/api-reference/file-conventions/page
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Server-rendered lists with search, sort and pagination in the URL.

## Example
Own summary of the source page, tokens only.
```tsx
export default async function Page({
  searchParams,
}: {
  searchParams: Promise<{ [key: string]: string | string[] | undefined }>
}) {
  const { page = "1", sort = "asc", query = "" } = await searchParams
  const items = await listItems({ page: Number(page), sort, query })
  if (items.length === 0) return <EmptyResults query={query} />
  return <ItemTable items={items} />
}
```

## Adapt to another stack
Other routers pass query objects to loaders. Validate with zod (see zod-safeparse-result) before use.

## Anti-patterns
Trusting the strings (NaN page); reading searchParams in a layout (not available); no empty branch for a filter with no hits.

## Check
An invalid page falls back to the first, and a filter with no results shows an empty state that names the filter.
