---
id: wcag-3-3-7-redundant-entry
title: WCAG 2.2 3.3.7 Redundant Entry
source: https://www.w3.org/WAI/WCAG22/Understanding/redundant-entry.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Multi-step forms, checkout, onboarding, a billing address that repeats the shipping one.

## Example
Own summary of the source, tokens only.
```tsx
<input name="billing" autoComplete="street-address" defaultValue={shipping.street} />
<label><input type="checkbox" checked={same} onChange={toggle} /> Same as shipping</label>
```

## Adapt to another stack
Keep earlier answers in state or the URL and prefill or offer them; any stack works.

## Anti-patterns
Asking for the email twice; wiping a step when the user goes back.

## Check
No static rule. Walk the form flow and list any field asked twice. Owner: state.
