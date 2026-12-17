---
id: apg-alertdialog
title: WAI-ARIA APG alert and message dialog
source: https://www.w3.org/WAI/ARIA/apg/patterns/alertdialog/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Confirmations for destructive actions.

## Example
Own summary of the W3C WAI-ARIA Authoring Practices alert dialog pattern (link and summary only).
```tsx
<div role="alertdialog" aria-modal="true" aria-labelledby="t" aria-describedby="d" className="rounded-lg border border-border bg-background p-6" />
```

## Adapt to another stack
alert-dialog in shadcn/ui follows it; verify in any other library.

## Anti-patterns
Initial focus on the destructive button.

## Check
Screen reader reads title and description on open.
