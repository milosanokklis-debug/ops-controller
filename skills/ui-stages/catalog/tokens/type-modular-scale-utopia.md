---
id: type-modular-scale-utopia
title: Type scale: modular ratio steps from a base size
source: https://utopia.fyi/type/calculator/
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Choosing font sizes for `--text-*` tokens.

## Example
Own summary of the Utopia calculator: set a base size and a scale ratio, step 0 is the base, negative steps go smaller and
positive steps larger (`size = base * ratio^step`). Utopia lets the base (e.g. 18px to 20px) and ratio (1.2 to 1.25) differ
at the smallest and largest viewport and outputs `--step-0` style properties. With base 16px and ratio 1.25 the steps are
0.64, 0.8, 1, 1.25, 1.5625, 1.9531, 2.4414 rem (xs..3xl in `ui_tokens.py`).

## Adapt to another stack
Name the steps like Tailwind (`xs`..`3xl`) so `--text-lg` gives `text-lg`. Keep sizes in `rem`.

## Anti-patterns
Sizes picked one by one with no ratio. Pixels instead of `rem` (ignores the user's font setting).

## Check
Neighbouring steps differ by the ratio (within rounding).
