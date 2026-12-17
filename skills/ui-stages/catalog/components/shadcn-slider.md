---
id: shadcn-slider
title: shadcn/ui Slider: a value in a range
source: https://ui.shadcn.com/docs/components/slider
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A numeric value where approximate position matters more than the exact number.

## Example
Own summary of the shadcn/ui Slider docs (MIT): a Radix Slider with value or defaultValue arrays, min, max and step.
```tsx
const track = "relative h-1.5 w-full grow overflow-hidden rounded-full bg-secondary"
const range = "absolute h-full bg-primary"
const thumb = "block size-4 rounded-full border border-primary bg-background focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
```

## Adapt to another stack
Native input type=range with accent-color from var(--primary).

## Anti-patterns
No visible value or label; step so fine that arrow keys are useless.

## Check
Arrow keys step the value; Home and End jump to the ends; disabled blocks input.
