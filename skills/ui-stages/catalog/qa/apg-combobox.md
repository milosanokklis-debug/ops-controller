---
id: apg-combobox
title: APG combobox pattern
source: https://www.w3.org/WAI/ARIA/apg/patterns/combobox/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Autocomplete, search suggestions and selects with typing.

## Example
Own summary of the source, tokens only.
```tsx
<input role="combobox" aria-expanded={open} aria-controls="opts" aria-activedescendant={active} aria-autocomplete="list">
<ul role="listbox" id="opts"></ul>
```

## Adapt to another stack
Focus stays in the input; the active option is named by aria-activedescendant; Escape closes.

## Anti-patterns
Moving DOM focus into the list; suggestions that no screen reader hears; no count announcement.

## Check
No static rule. Type, arrow down, select, Escape. Owner: components.
