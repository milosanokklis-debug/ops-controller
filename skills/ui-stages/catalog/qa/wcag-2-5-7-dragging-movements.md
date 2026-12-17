---
id: wcag-2-5-7-dragging-movements
title: WCAG 2.2 2.5.7 Dragging Movements
source: https://www.w3.org/WAI/WCAG22/Understanding/dragging-movements.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Sortable lists, sliders, kanban boards, map pins, file drop zones.

## Example
Own summary of the source, tokens only.
```tsx
<li>
  <span>{item.name}</span>
  <button aria-label={`Move ${item.name} up`} onClick={() => move(item.id, -1)}>Up</button>
  <button aria-label={`Move ${item.name} down`} onClick={() => move(item.id, 1)}>Down</button>
</li>
```

## Adapt to another stack
Keep the drag and add a single-pointer alternative: buttons, a menu, or click to pick then click to drop.

## Anti-patterns
Drag-only reordering; sliders with no input field; swipe-only delete.

## Check
No static rule. For each drag handler look for a button or keyboard alternative. Owner: components.
