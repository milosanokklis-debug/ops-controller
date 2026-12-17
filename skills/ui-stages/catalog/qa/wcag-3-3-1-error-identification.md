---
id: wcag-3-3-1-error-identification
title: WCAG 2.2 3.3.1 Error Identification
source: https://www.w3.org/WAI/WCAG22/Understanding/error-identification.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Form validation and failed requests.

## Example
Own summary of the source, tokens only.
```tsx
<input id="email" aria-invalid="true" aria-describedby="email-error">
<p id="email-error" role="alert">Enter an email like name@example.com.</p>
```

## Adapt to another stack
Say which field and what to do, in text, next to the field; focus the first error on submit.

## Anti-patterns
Red border only; one generic error at the top; an error that disappears on blur.

## Check
No static rule. Submit each form empty and with bad data. Owner: state.
