---
id: mdn-aria-busy-loading
title: MDN aria-busy: mark a loading region
source: https://developer.mozilla.org/en-US/docs/Web/Accessibility/ARIA/Reference/Attributes/aria-busy
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
Skeletons and any region that fills in after load.

## Example
Own summary of the source page, tokens only.
```tsx
<section aria-busy={isPending} aria-live="polite">
  {isPending ? <ListSkeleton /> : <List items={data} />}
</section>
```

## Adapt to another stack
Plain HTML sets the attribute from script; frameworks bind it to the pending flag.

## Anti-patterns
Leaving aria-busy true after an error; skeleton blocks announced one by one; no text alternative like Loading.

## Check
Pending sets aria-busy true on the region and error or success sets it false.
