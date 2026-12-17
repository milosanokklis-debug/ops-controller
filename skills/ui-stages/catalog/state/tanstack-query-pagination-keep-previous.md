---
id: tanstack-query-pagination-keep-previous
title: TanStack Query paginated queries without a flash of loading
source: https://tanstack.com/query/latest/docs/framework/react/guides/paginated-queries
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Numbered pages and next/previous controls over a server API.

## Example
Own summary of the source page, tokens only.
```tsx
const { data, isPlaceholderData } = useQuery({
  queryKey: ["projects", page],
  queryFn: () => fetchProjects(page),
  placeholderData: keepPreviousData,
})

<button disabled={isPlaceholderData || !data?.hasMore} onClick={() => setPage(page + 1)}>
  Next
</button>
```

## Adapt to another stack
Other clients: keep the previous result in a ref while the new request runs. Keep the page in the URL (see nextjs-url-search-params-page-prop).

## Anti-patterns
Page not in the key (stale data); the table going empty between pages; Next stays enabled past the last page.

## Check
Clicking Next never shows the skeleton again after the first load; the last page disables Next.
