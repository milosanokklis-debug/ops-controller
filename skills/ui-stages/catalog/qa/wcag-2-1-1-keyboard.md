---
id: wcag-2-1-1-keyboard
title: WCAG 2.2 2.1.1 Keyboard
source: https://www.w3.org/WAI/WCAG22/Understanding/keyboard.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Custom widgets, menus, carousels, drag handles, anything with onClick on a non-button.

## Example
Own summary of the source, tokens only.
```tsx
<button type="button" onClick={open}>Open menu</button>
```

## Adapt to another stack
Use native button, a and input first; a div with a role needs tabindex 0 and key handlers for Enter and Space.

## Anti-patterns
<div onClick>; hover-only menus; a custom select that ignores arrow keys.

## Check
No static rule. Operate every control with the keyboard alone at 1440. Owner: components.
