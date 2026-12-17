---
id: mdn-role-alert-error-state
title: MDN role=alert: assertive error messages
source: https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Roles/alert_role
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
Form errors, failed requests, session expiry.

## Example
Own summary of the source page, tokens only.
```tsx
<div role="alert" className="border border-(--color-danger) p-(--space-4)">
  <p>Projects could not be loaded.</p>
  <button onClick={retry}>Retry</button>
</div>
```

## Adapt to another stack
Same role in any framework. Less urgent notices use role status or aria-live polite.

## Anti-patterns
Many alerts at once; alert for success messages; an error with no recovery action.

## Check
An error view says what failed and offers Retry or a next step.
