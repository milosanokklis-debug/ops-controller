---
id: mdn-role-status-empty-state
title: MDN role=status: polite empty and progress messages
source: https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/status_role
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
Empty states after a search or filter, saved messages, loading text.

## Example
Own summary of the source page, tokens only.
```tsx
<div role="status" className="grid gap-(--space-2) p-(--space-6)">
  <p>No projects match this filter.</p>
  <button onClick={clearFilters}>Clear filters</button>
</div>
```

## Adapt to another stack
ARIA live regions work in any framework; render the container early and change its text so the change is announced.

## Anti-patterns
An empty state that is a blank area; a dead end with no action; mounting the region together with its text (not announced).

## Check
Every list has an empty view with a message and one next action.
