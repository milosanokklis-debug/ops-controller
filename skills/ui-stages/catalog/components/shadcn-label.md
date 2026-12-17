---
id: shadcn-label
title: shadcn/ui Label: the accessible name of a control
source: https://ui.shadcn.com/docs/components/label
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Every form control without exception.

## Example
Own summary of the shadcn/ui Label docs (MIT): an accessible label associated with a control.
```tsx
const label = "text-sm font-medium leading-none text-foreground peer-disabled:cursor-not-allowed peer-disabled:opacity-70"
```

## Adapt to another stack
A native label element with for and id works in any stack.

## Anti-patterns
A placeholder or title attribute as the only name.

## Check
Clicking the label focuses the control; a screen reader reads the label with the control.
