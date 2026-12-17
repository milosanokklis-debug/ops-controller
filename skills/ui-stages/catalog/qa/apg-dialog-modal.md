---
id: apg-dialog-modal
title: APG modal dialog pattern
source: https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Confirmations, forms and detail views that block the page.

## Example
Own summary of the source, tokens only.
```tsx
<dialog aria-labelledby="dlg-title">
  <h2 id="dlg-title">Delete project</h2>
  <button autoFocus>Cancel</button>
</dialog>
```

## Adapt to another stack
Native dialog with showModal gives the focus trap and Escape; otherwise add role dialog, aria-modal and a trap.

## Anti-patterns
No title; focus left on the trigger behind the overlay; no way to close with Escape.

## Check
No static rule. Open it with the keyboard, tab around, press Escape, confirm focus returns. Owner: components.
