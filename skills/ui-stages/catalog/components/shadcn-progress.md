---
id: shadcn-progress
title: shadcn/ui Progress: how far a task is
source: https://ui.shadcn.com/docs/components/progress
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A task with a known completion. Unknown duration: skeleton or a spinner.

## Example
Own summary of the shadcn/ui Progress docs (MIT): an indicator of task completion, usually a bar.
```tsx
const track = "relative h-2 w-full overflow-hidden rounded-full bg-primary/20"
const indicator = "h-full w-full flex-1 bg-primary transition-all"
```

## Adapt to another stack
Native progress element, or role=progressbar with aria-valuenow, aria-valuemin and aria-valuemax.

## Anti-patterns
A fake bar that fills on a timer; no accessible value.

## Check
aria-valuenow follows the value and the label names the task.
