---
id: wai-breadcrumb-pattern
title: WAI-ARIA breadcrumb: a labelled nav and aria-current
source: https://www.w3.org/WAI/ARIA/apg/patterns/breadcrumb/
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
Any breadcrumb, with any component kit. It is the accessibility rule behind the shadcn breadcrumb.

## Example
Own summary of the source page, tokens only.
```tsx
// own summary of the WAI-ARIA Authoring Practices breadcrumb pattern
export function Trail() {
  return (
    <nav aria-label="Breadcrumb">
      <ol className="flex gap-2 text-muted-foreground">
        <li><a href="/">Home</a></li>
        <li><a href="/projects" aria-current="page">Projects</a></li>
      </ol>
    </nav>
  )
}
```

## Adapt to another stack
Same markup in every stack. Style the separator with CSS content so screen readers skip it.

## Anti-patterns
No label on the nav; no aria-current on the current page; a visible separator character in the markup.

## Check
A screen reader announces a Breadcrumb navigation landmark and names the current page.
