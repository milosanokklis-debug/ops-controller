---
id: dtcg-extensions
title: DTCG $extensions: keep tool data next to a token
source: https://www.designtokens.org/tr/drafts/format/
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
A tool needs extra data about a token or a file (here: the contrast pairs the checker verifies).

## Example
From the draft (own summary): `$extensions` is an optional object on a token, group or the file root. Keys should be
reverse-domain style to avoid clashes, tools must preserve extension data they do not read, and the data should be
metadata, not what the token's value depends on.
```json
"$extensions": { "ui-tokens": { "pairs": [ { "foreground": "color.light.foreground", "background": "color.light.background" } ] } }
```

## Adapt to another stack
Plain JSON, any stack. `scripts/ui_tokens.py` stores the foreground/background pairs it checks under `$extensions.ui-tokens.pairs`; other tools ignore them.

## Anti-patterns
Putting a token's real value in `$extensions`. A key like `data` that another tool may also use.

## Check
Run the file through a second reader (Style Dictionary) and confirm the extension block is untouched.
