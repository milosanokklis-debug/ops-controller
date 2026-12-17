---
id: shadcn-textarea
title: shadcn/ui Textarea: multi-line entry
source: https://ui.shadcn.com/docs/components/textarea
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Free text longer than one line: comments, descriptions.

## Example
Own summary of the shadcn/ui Textarea docs (MIT): a styled native textarea that takes the same state styles as Input.
```tsx
const textarea = "min-h-16 w-full resize-y rounded-md border border-input bg-transparent px-3 py-2 text-sm placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring aria-invalid:border-destructive disabled:cursor-not-allowed disabled:opacity-50"
```

## Adapt to another stack
Reuse the Input classes; only the height and resize rules differ.

## Anti-patterns
A copy of the Input styles that drifts; fixed height that clips long text.

## Check
Typing past the minimum height grows or scrolls the box; focus-visible shows the ring.
