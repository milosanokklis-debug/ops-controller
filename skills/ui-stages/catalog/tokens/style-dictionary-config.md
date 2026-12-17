---
id: style-dictionary-config
title: Style Dictionary config: source, platforms, files, buildPath
source: https://styledictionary.com/reference/config/
license: Apache-2.0
copied: true
read_on: 2026-12-17
---

## When to use
You want the tokens built into CSS (or other platforms) by Style Dictionary instead of `scripts/ui_tokens.py`.

## Example
Copied from the Style Dictionary docs (Apache-2.0, Amazon.com, Inc.), shortened:
```json
{
  "source": ["tokens/**/*.json"],
  "platforms": {
    "scss": {
      "transformGroup": "scss",
      "prefix": "sd",
      "buildPath": "build/scss/",
      "files": [{ "destination": "_variables.scss", "format": "scss/variables" }]
    }
  }
}
```
`buildPath` must end with a slash. A config can be JSON or a JS module (`config.json` or `config.js` by default).

## Adapt to another stack
For Next.js + Tailwind v4 use one platform with `format: "css/variables"` and `destination: "tokens.css"`; run it from an npm script (`style-dictionary build`) before `next build`. Adds one dev dependency.

## Anti-patterns
A trailing-slash-less `buildPath`. One platform per output file instead of several `files`.

## Check
`npx style-dictionary build` writes the file named in `files[].destination`; commit it and diff it in review.
