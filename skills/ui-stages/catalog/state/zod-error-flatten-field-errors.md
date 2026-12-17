---
id: zod-error-flatten-field-errors
title: zod flattenError: field errors for a form
source: https://zod.dev/error-formatting
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Turning a failed parse into messages beside inputs, from a server action or a resolver.

## Example
Own summary of the source page, tokens only.
```tsx
const result = schema.safeParse(values)
if (!result.success) {
  const { formErrors, fieldErrors } = z.flattenError(result.error)
  return { formErrors, fieldErrors }
}

// <p role="alert" id="email-error">{state.fieldErrors?.email?.[0]}</p>
```

## Adapt to another stack
Any error format works if every field has a message array and the form has a top-level slot.

## Anti-patterns
Showing raw ZodError JSON; only the first form-level error; messages not linked to inputs with aria-describedby.

## Check
Each invalid input has aria-invalid and its message linked by aria-describedby.
