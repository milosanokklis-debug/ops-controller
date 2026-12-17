---
id: wcag-2-1-2-no-keyboard-trap
title: WCAG 2.2 2.1.2 No Keyboard Trap
source: https://www.w3.org/WAI/WCAG22/Understanding/no-keyboard-trap.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Modals, embedded widgets, editors, iframes.

## Example
Own summary of the source, tokens only.
```tsx
<dialog ref={ref} onClose={returnFocus}>
  <button onClick={() => ref.current?.close()}>Close</button>
</dialog>
```

## Adapt to another stack
Focus can enter and leave any widget with Tab or Escape; a modal traps on purpose but Escape closes it.

## Anti-patterns
A map or editor that swallows Tab; a modal with no close key; focus lost to body after close.

## Check
No static rule. Tab in and out of each widget. Owner: components.
