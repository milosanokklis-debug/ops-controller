---
id: shadcn-form
title: shadcn/ui Form: labelled fields with validation messages
source: https://ui.shadcn.com/docs/components/form
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Any form with validation. Use one Field wrapper so every control gets the same wiring.

## Example
Own summary of the shadcn/ui Form docs (MIT): fields built on react-hook-form with a schema validator. The wrapper links label, control, hint and error message.
```tsx
const message = "text-sm font-medium text-destructive"
const hint = "text-sm text-muted-foreground"
const field = "grid gap-2"
```

## Adapt to another stack
Without react-hook-form keep the structure: id, aria-describedby for hint and error, aria-invalid on the control.

## Anti-patterns
An error shown only as red text with no aria link; validation messages that vanish on blur.

## Check
An invalid field has aria-invalid and its error id in aria-describedby.
