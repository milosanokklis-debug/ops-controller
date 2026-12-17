---
id: shadcn-checkbox
title: shadcn/ui Checkbox: checked, unchecked and indeterminate
source: https://ui.shadcn.com/docs/components/checkbox
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Independent yes or no choices and select-all rows.

## Example
Own summary of the shadcn/ui Checkbox docs (MIT): a Radix Checkbox with an indicator that shows on checked. Always pair it with a Label.
```tsx
const checkbox = "size-4 shrink-0 rounded-sm border border-primary focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 data-[state=checked]:bg-primary data-[state=checked]:text-primary-foreground"
```

## Adapt to another stack
Native input type=checkbox with accent-color set from var(--primary) is the smallest stack-free version.

## Anti-patterns
A checkbox without a label; encoding checked state in a class name you set yourself.

## Check
Space toggles it, the label click toggles it, indeterminate is announced as mixed.
