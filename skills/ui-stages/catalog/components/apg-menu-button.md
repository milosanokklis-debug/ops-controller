---
id: apg-menu-button
title: WAI-ARIA APG menu button
source: https://www.w3.org/WAI/ARIA/apg/patterns/menu-button/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Checking dropdown and context menus.

## Example
Own summary of the W3C WAI-ARIA Authoring Practices menu button pattern (link and summary only).
```tsx
<button aria-haspopup="menu" aria-expanded="false" className="rounded-md border border-border px-3 py-2">Actions</button>
```

## Adapt to another stack
Radix Dropdown Menu implements it; for custom code follow the key table of the pattern.

## Anti-patterns
A menu of links used as site navigation.

## Check
Enter or Down opens and focuses the first item; Escape closes and returns focus.
