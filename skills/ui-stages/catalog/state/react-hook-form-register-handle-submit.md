---
id: react-hook-form-register-handle-submit
title: react-hook-form: register, handleSubmit and field errors
source: https://react-hook-form.com/get-started
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Any form with more than one field or any validation.

## Example
Own summary of the source page, tokens only.
```tsx
const { register, handleSubmit, formState: { errors } } = useForm({ defaultValues: { email: "" } })

<form onSubmit={handleSubmit(onSubmit)}>
  <input {...register("email", { required: "Email is required" })} aria-invalid={!!errors.email} />
  {errors.email && <p role="alert">{errors.email.message}</p>}
  <button type="submit">Save</button>
</form>
```

## Adapt to another stack
Other stacks: Vue VeeValidate, Svelte superforms, Angular reactive forms: register field, validate on submit, show the message beside the field.

## Anti-patterns
Missing defaultValues (uncontrolled warnings); errors with no role alert or aria-invalid; validating only on the server.

## Check
Submitting an empty form shows each message beside its field and focuses the first invalid one.
