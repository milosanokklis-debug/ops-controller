---
id: apg-listbox
title: APG listbox pattern
source: https://www.w3.org/WAI/ARIA/apg/patterns/listbox/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Custom select lists and pickers with single or multiple choice.

## Example
Own summary of the source, tokens only.
```tsx
<ul role="listbox" aria-label="Sort by" tabIndex={0} aria-activedescendant={active}>
  <li role="option" aria-selected="true" id="o1">Name</li>
</ul>
```

## Adapt to another stack
Prefer a native select; a custom listbox needs arrows, Home, End and type-ahead.

## Anti-patterns
options with no selected state; mouse-only custom select; no accessible name.

## Check
No static rule. Operate with arrows, Home, End and type-ahead. Owner: components.
