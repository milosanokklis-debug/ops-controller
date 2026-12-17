---
id: apg-tabs
title: WAI-ARIA APG tabs: roving tabindex
source: https://www.w3.org/WAI/ARIA/apg/patterns/tabs/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Checking tabs.

## Example
Own summary of the W3C WAI-ARIA Authoring Practices tabs pattern (link and summary only).
```Tab moves out of the list; arrows move inside.
<div role="tablist" className="inline-flex rounded-lg bg-muted p-1">
  <button role="tab" aria-selected="true" className="rounded-md bg-background px-3 py-1">One</button>
</div>
```

## Adapt to another stack
tsx

## Anti-patterns
Radix Tabs implements it; for custom code set aria-controls and tabindex.

## Check
Every tab in the tab order.
