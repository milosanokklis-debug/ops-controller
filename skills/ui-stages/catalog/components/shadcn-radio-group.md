---
id: shadcn-radio-group
title: shadcn/ui Radio Group: one choice from a few
source: https://ui.shadcn.com/docs/components/radio-group
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A single choice from 2 to 5 visible options.

## Example
Own summary of the shadcn/ui Radio Group docs (MIT): a Radix RadioGroup where the group is the form control and each item carries its value.
```tsx
const item = "aspect-square size-4 rounded-full border border-primary text-primary focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
const group = "grid gap-3"
```

## Adapt to another stack
Native radio inputs sharing one name give the same keyboard model.

## Anti-patterns
Using checkboxes for an exclusive choice; separate tab stops for each radio.

## Check
Tab enters the group once; arrow keys change the choice.
