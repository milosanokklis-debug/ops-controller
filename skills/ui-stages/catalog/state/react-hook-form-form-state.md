---
id: react-hook-form-form-state
title: react-hook-form formState: isSubmitting, isDirty, isValid
source: https://react-hook-form.com/docs/useform/formstate
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Disabling Save until the form is dirty and valid, and showing saving and saved feedback.

## Example
Own summary of the source page, tokens only.
```tsx
const { handleSubmit, formState: { isSubmitting, isDirty, isValid, isSubmitSuccessful } } = form

<button disabled={!isDirty || !isValid || isSubmitting}>
  {isSubmitSuccessful ? "Saved" : "Save"}
</button>
```

## Adapt to another stack
Other form libraries expose the same flags; otherwise keep a pending boolean around the submit promise.

## Anti-patterns
Reading formState conditionally (no subscription); a submit handler that does not return its promise, so isSubmitting is always false.

## Check
The submit handler returns its promise; Save is disabled during submit and after it, until the form is dirty again.
