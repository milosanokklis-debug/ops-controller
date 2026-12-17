---
id: tanstack-query-basic-states
title: TanStack Query useQuery: pending, error and success branches
source: https://tanstack.com/query/latest/docs/framework/react/guides/queries
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Client-side reads: data that changes with user input, needs refetch, or is shared by several components.

## Example
Own summary of the source page, tokens only.
```tsx
const { isPending, isError, error, data } = useQuery({
  queryKey: ["todos"],
  queryFn: fetchTodoList,
})

if (isPending) return <ListSkeleton />
if (isError) return <p role="alert">{error.message}</p>
if (data.length === 0) return <EmptyTodos />
return <TodoList items={data} />
```

## Adapt to another stack
SWR exposes isLoading and error; Apollo exposes loading and error. Keep the four-way branch (loading, error, empty, data).

## Anti-patterns
Checking data before status; treating an empty array as loading; showing a spinner on every background refetch.

## Check
Every useQuery has all four branches; a paused fetch (offline) is shown as such, not as endless loading.
