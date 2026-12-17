---
id: dtcg-groups-type-inheritance
title: DTCG groups: nesting and $type inherited from the group
source: https://www.designtokens.org/tr/drafts/format/
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Organising `tokens.json` into `palette`, `color`, `text`, `spacing`, `radius`, `shadow`, `duration`, `ease`.

## Example
From the draft (own summary): any object without `$value` is a group. A `$type` on the group applies to every token
under it unless the token sets its own, so a whole palette can declare `color` once. A token whose type cannot be
found by walking up is invalid. `$extends` lets one group inherit and deep-merge another.
```json
{ "spacing": { "$type": "dimension", "base": { "$value": "0.25rem" } } }
```

## Adapt to another stack
The CSS prefix comes from the group path: `radius.md` becomes `--radius-md`, which is the name Tailwind v4 turns into `rounded-md`. Name groups after the Tailwind namespaces (`color`, `text`, `spacing`, `radius`, `shadow`, `ease`).

## Anti-patterns
Deep nesting for its own sake. Group names that do not match a Tailwind namespace, so no utility is generated.

## Check
Every leaf resolves to a type, by its own `$type` or the nearest group; `ui_tokens.py check` fails a token with neither.
