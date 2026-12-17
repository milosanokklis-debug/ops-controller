---
id: react-use-optimistic
title: React useOptimistic: show the result before the server answers
source: https://react.dev/reference/react/useOptimistic
license: CC-BY-4.0
copied: false
read_on: 2026-12-17
---

## When to use
Likes, toggles, adding a row to a list: cheap actions that almost always succeed.

## Example
Own summary of the source page, tokens only.
```tsx
function LikeButton({ likes, saveLikes }) {
  const [serverLikes, setServerLikes] = useState(likes)
  const [optimisticLikes, setOptimisticLikes] = useOptimistic(serverLikes)

  function onClick() {
    startTransition(async () => {
      setOptimisticLikes((n) => n + 1)
      setServerLikes(await saveLikes(serverLikes + 1))
    })
  }
  return <button onClick={onClick}>{optimisticLikes}</button>
}
```

## Adapt to another stack
TanStack Query: use mutation variables or onMutate with rollback (see tanstack-query-optimistic-cache). Elsewhere keep a pending copy and drop it on failure.

## Anti-patterns
Calling the setter outside a transition; optimistic UI for actions that often fail or are irreversible; no visible error when it reverts.

## Check
A failed action shows an error message and the old value; the optimistic row is marked as pending for assistive tech.
