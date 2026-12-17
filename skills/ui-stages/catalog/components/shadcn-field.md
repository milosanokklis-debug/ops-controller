---
id: shadcn-field
title: shadcn/ui Field: label, control, description and error as one unit
source: https://ui.shadcn.com/docs/components/field
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Every form row; it replaces ad-hoc spacing divs.

## Example
Own summary of the shadcn/ui Field docs (MIT): a wrapper that lays out and wires a form control with its label and messages.
```tsx
const field = "group/field flex w-full flex-col gap-2 data-[invalid=true]:text-destructive"
const description = "text-sm text-muted-foreground"
```

## Adapt to another stack
A fieldset or div with the same ids and aria-describedby wiring.

## Anti-patterns
Spacing divs between label and input; an error with no link to the control.

## Check
A single data-invalid switch turns on the error styling for label, control and message.
