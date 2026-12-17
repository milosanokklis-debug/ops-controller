---
id: shadcn-breadcrumb
title: shadcn/ui Breadcrumb: the path to the current page
source: https://ui.shadcn.com/docs/components/breadcrumb
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Deep hierarchies where the user needs the way back up.

## Example
Own summary of the shadcn/ui Breadcrumb docs (MIT): the path to the current resource as a hierarchy of links.
```tsx
const list = "flex flex-wrap items-center gap-1.5 text-sm text-muted-foreground"
const page = "font-normal text-foreground"
```

## Adapt to another stack
A nav with aria-label=breadcrumb and an ol; the separators are decorative.

## Anti-patterns
Breadcrumbs for a flat site; the current page as a link.

## Check
The current item has aria-current=page and separators are hidden from screen readers.
