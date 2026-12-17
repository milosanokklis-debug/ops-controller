---
id: apg-tabs
title: APG tabs pattern
source: https://www.w3.org/WAI/ARIA/apg/patterns/tabs/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Panels where one is visible at a time.

## Example
Own summary of the source, tokens only.
```tsx
<div role="tablist">
  <button role="tab" aria-selected="true" aria-controls="p1" id="t1">Overview</button>
</div>
<div role="tabpanel" id="p1" aria-labelledby="t1" tabIndex={0}></div>
```

## Adapt to another stack
Roving tabindex with arrow keys between tabs; Tab moves into the panel.

## Anti-patterns
Every tab in the tab order; aria-selected not updated; a panel with no label.

## Check
No static rule. Tab to the tablist then use arrows. Owner: components.
