---
id: wcag-3-3-8-accessible-authentication
title: WCAG 2.2 3.3.8 Accessible Authentication (Minimum)
source: https://www.w3.org/WAI/WCAG22/Understanding/accessible-authentication-minimum.html
license: W3C-Document-License
copied: false
read_on: 2026-12-17
---

## When to use
Sign-in, two-factor and password reset screens.

## Example
Own summary of the source, tokens only.
```tsx
<input type="password" name="password" autoComplete="current-password" />
<input inputMode="numeric" autoComplete="one-time-code" name="code" />
```

## Adapt to another stack
Allow paste and password managers; offer a passkey, magic link or copy-paste code instead of a memory or puzzle test.

## Anti-patterns
Blocked paste; a CAPTCHA with no alternative; autocomplete off on password fields.

## Check
No static rule. Check autocomplete attributes and that paste is not cancelled. Owner: state.
