---
id: shadcn-form-react-hook-form-zod
title: shadcn/ui forms: react-hook-form, zod and field errors
source: https://ui.shadcn.com/docs/forms/react-hook-form
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Forms in a shadcn/ui project that need validation and accessible errors.

## Example
Own summary of the source page, tokens only.
```tsx
<Controller
  name="title"
  control={form.control}
  render={({ field, fieldState }) => (
    <Field data-invalid={fieldState.invalid}>
      <FieldLabel htmlFor="title">Title</FieldLabel>
      <Input {...field} id="title" aria-invalid={fieldState.invalid} />
      {fieldState.invalid && <FieldError errors={[fieldState.error]} />}
    </Field>
  )}
/>
```

## Adapt to another stack
Without shadcn: the same wiring with your own Field component: label, input, message, aria-invalid.

## Anti-patterns
Messages written in the component instead of the schema; invalid state shown by colour alone.

## Check
Each invalid field has a text message, aria-invalid and a visible non-colour cue.
