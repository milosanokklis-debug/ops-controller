---
id: apg-table
title: WAI-ARIA APG table: semantic table markup
source: https://www.w3.org/WAI/ARIA/apg/patterns/table/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Checking any data table.

## Example
Own summary of the W3C WAI-ARIA Authoring Practices table pattern (link and summary only).
```Each column has a th with scope=col.
<table className="w-full text-sm">
  <caption className="text-muted-foreground">Invoices</caption>
  <thead><tr><th scope="col" className="text-left">Name</th></tr></thead>
</table>
```

## Adapt to another stack
tsx

## Anti-patterns
Use native elements; add roles only on a div-based grid.

## Check
Header cells as td; no caption.
