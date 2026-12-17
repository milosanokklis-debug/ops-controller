---
id: apg-menu-button
title: APG menu button pattern
source: https://www.w3.org/WAI/ARIA/apg/patterns/menu-button/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
A button that opens a list of actions.

## Example
Own summary of the source, tokens only.
```tsx
<button aria-haspopup="menu" aria-expanded={open} aria-controls="actions">Actions</button>
<ul role="menu" id="actions" hidden={!open}>
  <li role="menuitem" tabIndex={-1}>Rename</li>
</ul>
```

## Adapt to another stack
Arrow keys move between items, Escape closes and refocuses the button; use a menu role only for real menus.

## Anti-patterns
role menu on a navigation list; items that are not focusable; no Escape.

## Check
No static rule. Drive it with Enter, arrows and Escape. Owner: components.
