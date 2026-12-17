---
id: react-use-action-state-server-action-errors
title: React useActionState: pending flag and returned errors for an action
source: https://react.dev/reference/react/useActionState
license: CC-BY-4.0
copied: false
read_on: 2026-12-17
---

## When to use
A form that calls a server action and must show validation errors and a disabled submit while pending.

## Example
Own summary of the source page, tokens only.
```tsx
const [state, formAction, isPending] = useActionState(saveName, { error: null })

return (
  <form action={formAction}>
    <input name="name" disabled={isPending} aria-invalid={state.error !== null} />
    <button type="submit" disabled={isPending}>Save</button>
    {state.error && <p role="alert" className="text-(--color-danger)">{state.error}</p>}
  </form>
)
```

## Adapt to another stack
Without React 19 use local state plus a pending boolean around the submit handler. Keep the error in state, not thrown.

## Anti-patterns
Throwing for a validation failure; leaving the button enabled while pending (double submit); an error with no role alert.

## Check
Submit is disabled while pending and the returned error appears in a role alert next to the field.
