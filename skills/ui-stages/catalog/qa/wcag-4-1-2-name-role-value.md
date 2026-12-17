---
id: wcag-4-1-2-name-role-value
title: WCAG 2.2 4.1.2 Name, Role, Value
source: https://www.w3.org/WAI/WCAG22/Understanding/name-role-value.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Buttons, links and custom widgets.

## Example
Own summary of the source, tokens only.
```html
<button type="button" aria-label="Close dialog"><svg aria-hidden="true" focusable="false"></svg></button>
```

## Adapt to another stack
A control has a name, a role and exposes its state (aria-expanded, aria-pressed, aria-current).

## Anti-patterns
Icon-only buttons with no name; a div button with no role; stale aria-expanded.

## Check
Rules: button-name and link-name (no text, aria-label, aria-labelledby or title). Owner: qa.
