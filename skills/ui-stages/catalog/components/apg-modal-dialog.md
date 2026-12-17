---
id: apg-modal-dialog
title: WAI-ARIA APG modal dialog: focus and keys
source: https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Checking any dialog, sheet or popover that blocks the page.

## Example
Own summary of the W3C WAI-ARIA Authoring Practices modal dialog pattern. The text is not copied (W3C document license); this entry links and summarises.
```tsx
<div role="dialog" aria-modal="true" aria-labelledby="dlg-title" className="rounded-lg border border-border bg-background p-6">
  <h2 id="dlg-title">Title</h2>
</div>
```

## Adapt to another stack
Radix Dialog and a native dialog element implement this pattern; check against it.

## Anti-patterns
A modal with no accessible name; focus that escapes behind the overlay.

## Check
Tab cycles inside, Shift+Tab too, Escape closes, focus returns to the trigger.
