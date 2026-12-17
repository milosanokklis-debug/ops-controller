---
id: mdn-url-search-params-build
title: MDN URLSearchParams: build query strings safely
source: https://developer.mozilla.org/en-US/docs/Web/API/URLSearchParams
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
Any code that makes or edits a query string: links, fetch URLs, filter resets.

## Example
Own summary of the source page, tokens only.
```tsx
const params = new URLSearchParams(location.search)
params.set("page", "2")
params.delete("query")
params.append("tag", "design")
const href = location.pathname + "?" + params.toString()
```

## Adapt to another stack
Every runtime has URL and URLSearchParams; avoid string concatenation of user input.

## Anti-patterns
Concatenating raw input into the URL; set when append is meant (drops repeated keys); leaving stale page after a filter change.

## Check
Special characters in a search term survive a round trip through the URL.
