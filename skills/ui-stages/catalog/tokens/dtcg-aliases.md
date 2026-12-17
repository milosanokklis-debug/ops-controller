---
id: dtcg-aliases
title: DTCG aliases: {group.token} references and cycle errors
source: https://www.designtokens.org/tr/drafts/format/
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
A semantic token (`color.light.primary`) should point at a palette step instead of repeating its value.

## Example
In the draft (own summary): a curly-brace string such as `{palette.primary.600}` as a whole `$value` resolves to that
token's `$value`. Aliases may chain (a points to b points to c). A circular chain is an error. Token names cannot
contain `{`, `}` or `.`. A JSON Pointer `$ref` (`#/palette/primary/600/$value`) can reach into one part of a value.
```json
{ "palette": { "primary": { "600": { "$type": "color", "$value": "oklch(0.52 0.19 250)" } } },
  "color": { "light": { "primary": { "$type": "color", "$value": "{palette.primary.600}" } } } }
```

## Adapt to another stack
Tailwind v4 reads CSS, not JSON: the generator resolves `{palette.primary.600}` to `var(--color-primary-600)` in `tokens.css`. Keep the alias in `tokens.json` so a palette change moves every semantic token.

## Anti-patterns
Copying the same literal into several tokens. An alias to a name that does not exist. Two tokens that alias each other.

## Check
`ui_tokens.py check` names the token with a dangling alias or an `alias cycle`.
