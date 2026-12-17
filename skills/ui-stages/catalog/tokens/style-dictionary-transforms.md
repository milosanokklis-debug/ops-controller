---
id: style-dictionary-transforms
title: Style Dictionary transforms: attribute, name and value
source: https://styledictionary.com/reference/hooks/transforms/
license: Apache-2.0
copied: true
read_on: 2026-12-17
---

## When to use
The raw token needs changing for CSS: a unit added, a name kebab-cased, a color converted.

## Example
Copied from the Style Dictionary docs (Apache-2.0, Amazon.com, Inc.):
```js
import StyleDictionary from 'style-dictionary';
import { StopTransformError } from 'style-dictionary/utils';

StyleDictionary.registerTransform({
  name: 'dimension/validate',
  type: 'value',
  filter: (token) => token.type === 'dimension',
  transform: (token) => {
    if (typeof token.value === 'number') {
      throw new StopTransformError('Dimension tokens need a unit, e.g. "16px"');
    }
    return token.value;
  },
});
```
Transforms run in order per platform; use at most one name transform.

## Adapt to another stack
Register custom transforms in the file that holds the config (an `.mjs` build script in a Next.js repo). The filter keeps it from touching other types.

## Anti-patterns
Two name transforms (they override each other). A value transform with no filter that rewrites every token.

## Check
Build once and grep the output for a unitless dimension; the transform must have thrown instead.
