---
id: tanstack-query-mutation-states
title: TanStack Query useMutation: pending, error and success feedback
source: https://tanstack.com/query/latest/docs/framework/react/guides/mutations
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Create, update and delete calls from the client, where the button and a message must reflect the request.

## Example
Own summary of the source page, tokens only.
```tsx
const queryClient = useQueryClient()
const mutation = useMutation({
  mutationFn: createTodo,
  onSuccess: () => queryClient.invalidateQueries({ queryKey: ["todos"] }),
})

return (
  <>
    <button disabled={mutation.isPending} onClick={() => mutation.mutate(draft)}>Create</button>
    {mutation.isError && <p role="alert">{mutation.error.message}</p>}
    {mutation.isSuccess && <p role="status">Created</p>}
  </>
)
```

## Adapt to another stack
mutate fires and forgets; mutateAsync returns a promise for try/catch flows. Other clients: any pending flag around the POST.

## Anti-patterns
Not invalidating after success (stale list); enabling the button while pending; swallowing the error.

## Check
The button is disabled while pending; success and error each have a role status or alert message.
