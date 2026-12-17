---
id: wcag-4-1-3-status-messages
title: WCAG 2.2 4.1.3 Status Messages
source: https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Toasts, save confirmations, result counts, loading text.

## Example
Own summary of the source, tokens only.
```tsx
<p role="status">Saved 3 changes.</p>
```

## Adapt to another stack
Use role status or aria-live polite for updates; role alert only for urgent errors.

## Anti-patterns
A toast injected without a live region; focus stolen by a success message.

## Check
No static rule. Trigger each async action with a screen reader or read the live regions. Owner: state.
