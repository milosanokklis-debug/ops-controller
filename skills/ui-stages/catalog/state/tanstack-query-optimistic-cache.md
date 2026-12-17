---
id: tanstack-query-optimistic-cache
title: TanStack Query optimistic update with cache rollback
source: https://tanstack.com/query/latest/docs/framework/react/guides/optimistic-updates
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Several components show the same list and an edit must appear in all of them at once.

## Example
Own summary of the source page, tokens only.
```tsx
useMutation({
  mutationFn: saveTodo,
  onMutate: async (newTodo, context) => {
    await context.client.cancelQueries({ queryKey: ["todos"] })
    const previousTodos = context.client.getQueryData(["todos"])
    context.client.setQueryData(["todos"], (old) => [...old, newTodo])
    return { previousTodos }
  },
  onError: (err, newTodo, onMutateResult, context) => {
    context.client.setQueryData(["todos"], onMutateResult.previousTodos)
  },
  onSettled: (data, error, variables, onMutateResult, context) =>
    context.client.invalidateQueries({ queryKey: ["todos"] }),
})
```

## Adapt to another stack
Simpler variant: render the pending item from the mutation variables and isPending, no cache write. In other libraries snapshot, write, restore on error.

## Anti-patterns
Skipping cancelQueries (a refetch overwrites the guess); no rollback; no error message when the rollback happens.

## Check
Force the mutation to fail: the list returns to its old state and an error is shown.
