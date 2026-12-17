---
id: oklch-oklab-conversion
title: OKLCH to sRGB maths: the Oklab matrix for contrast checks
source: https://bottosson.github.io/posts/oklab/
license: MIT
copied: true
read_on: 2026-12-17
---

## When to use
A script must know the real color of an `oklch()` token, for the contrast check.

## Example
From Björn Ottosson's Oklab post (public domain, also MIT): linear sRGB to Oklab is
```
l = 0.4122214708 r + 0.5363325363 g + 0.0514459929 b
m = 0.2119034982 r + 0.6806995451 g + 0.1073969566 b
s = 0.0883024619 r + 0.2817188376 g + 0.6299787005 b
L = 0.2104542553 cbrt(l) + 0.7936177850 cbrt(m) - 0.0040720468 cbrt(s)
a = 1.9779984951 cbrt(l) - 2.4285922050 cbrt(m) + 0.4505937099 cbrt(s)
b = 0.0259040371 cbrt(l) + 0.7827717662 cbrt(m) - 0.8086757660 cbrt(s)
```
Go the other way (OKLCH: a = C cos H, b = C sin H) with the inverse matrix and the cubes. `scripts/ui_tokens.py` does this in about 10 lines.

## Adapt to another stack
Any language. In a Next.js repo do not ship this: run it in the build script or a test.

## Anti-patterns
Approximating OKLCH lightness with HSL lightness. Rounding the ratio before comparing it with 4.5.

## Check
A known pair (oklch(1 0 0) on oklch(0 0 0)) gives 21:1.
