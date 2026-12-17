---
id: tanstack-query-infinite-pagination
title: TanStack Query useInfiniteQuery: load more with a cursor
source: https://tanstack.com/query/latest/docs/framework/react/guides/infinite-queries
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Feeds and long lists with a Load more button or an intersection trigger.

## Example
Own summary of the source page, tokens only.
```tsx
const { data, fetchNextPage, hasNextPage, isFetchingNextPage } = useInfiniteQuery({
  queryKey: ["projects"],
  queryFn: ({ pageParam }) => fetchProjects(pageParam),
  initialPageParam: 0,
  getNextPageParam: (lastPage) => lastPage.nextCursor,
})

<button disabled={!hasNextPage || isFetchingNextPage} onClick={() => fetchNextPage()}>
  {isFetchingNextPage ? "Loading more" : "Load more"}
</button>
```

## Adapt to another stack
Cursor pagination in any stack: store the next cursor from the last response, stop when it is missing.

## Anti-patterns
Infinite scroll with no Load more fallback for keyboard users; no end-of-list message; page numbers as cursors when the list changes.

## Check
The end of the list is stated, the button is a real button, and a failed page keeps earlier pages visible.
