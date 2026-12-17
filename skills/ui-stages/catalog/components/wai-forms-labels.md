---
id: wai-forms-labels
title: WAI forms tutorial: label every control
source: https://www.w3.org/WAI/tutorials/forms/labels/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Any form control, including icon-only fields.

## Example
Own summary of the W3C WAI forms tutorial on labeling controls (link and summary only).
```tsx
<label htmlFor="email" className="text-sm font-medium text-foreground">Email</label>
<input id="email" className="rounded-md border border-input px-3 py-2" />
```

## Adapt to another stack
Same markup in any framework.

## Anti-patterns
Placeholder as the only label; label and control not linked.

## Check
Clicking the label focuses the control.
