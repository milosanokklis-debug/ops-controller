---
id: shadcn-switch
title: shadcn/ui Switch: an immediate on/off setting
source: https://ui.shadcn.com/docs/components/switch
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A setting that takes effect immediately, not a form value that waits for Submit.

## Example
Own summary of the shadcn/ui Switch docs (MIT): a Radix Switch (role switch) with a track and a thumb.
```tsx
const track = "inline-flex h-5 w-9 shrink-0 items-center rounded-full bg-input transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50 data-[state=checked]:bg-primary"
const thumb = "block size-4 rounded-full bg-background transition-transform data-[state=checked]:translate-x-4"
```

## Adapt to another stack
A button with role=switch and aria-checked gives the same semantics.

## Anti-patterns
A switch inside a form that needs Submit; colour alone showing state.

## Check
Space toggles, label is attached, the state change is announced.
