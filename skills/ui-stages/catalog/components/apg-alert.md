---
id: apg-alert
title: WAI-ARIA APG alert: announce a message without moving focus
source: https://www.w3.org/WAI/ARIA/apg/patterns/alert/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Toasts and inline errors that appear after load.

## Example
Own summary of the W3C WAI-ARIA Authoring Practices alert pattern (link and summary only).
```Inserting the text into an existing region is announced once.
<div role="alert" className="rounded-md border border-destructive/50 p-3 text-destructive">Saved failed</div>
```

## Adapt to another stack
tsx

## Anti-patterns
Mount the live region before it is filled so the text is announced.

## Check
Moving focus into a toast; many alerts at once.
