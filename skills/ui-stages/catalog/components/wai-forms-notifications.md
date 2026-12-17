---
id: wai-forms-notifications
title: WAI forms tutorial: tell users about errors
source: https://www.w3.org/WAI/tutorials/forms/notifications/
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Form validation, inline or on submit.

## Example
Own summary of the W3C WAI forms tutorial on user notification (link and summary only).
```tsx
<input aria-invalid="true" aria-describedby="email-error" className="border border-destructive" />
<p id="email-error" className="text-sm text-destructive">Enter an email like name@example.com</p>
```

## Adapt to another stack
Same markup in any framework.

## Anti-patterns
Colour alone marking the error; a generic message.

## Check
The error text is read when the field gets focus.
