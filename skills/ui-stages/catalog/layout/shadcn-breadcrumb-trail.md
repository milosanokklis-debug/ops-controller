---
id: shadcn-breadcrumb-trail
title: shadcn/ui Breadcrumb: path, current page, collapsed middle
source: https://ui.shadcn.com/docs/components/breadcrumb
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Hierarchies deeper than two levels: put the trail at the top of the main area. For long paths collapse the middle into an ellipsis menu.

## Example
Own summary of the source page, tokens only.
```tsx
// own summary of the Breadcrumb docs
export function Trail() {
  return (
    <Breadcrumb>
      <BreadcrumbList className="gap-2 text-muted-foreground">
        <BreadcrumbItem><BreadcrumbLink href="/">Home</BreadcrumbLink></BreadcrumbItem>
        <BreadcrumbSeparator />
        <BreadcrumbItem><BreadcrumbPage className="text-foreground">Alpha</BreadcrumbPage></BreadcrumbItem>
      </BreadcrumbList>
    </Breadcrumb>
  )
}
```

## Adapt to another stack
Without shadcn: nav with an aria-label, an ordered list, and aria-current=page on the last item (see the WAI breadcrumb entry).

## Anti-patterns
A trail on a flat site; the last item as a link; building the trail from the pathname in a server layout (it goes stale).

## Check
The trail is inside a nav with a label, the last item is the page, and long paths collapse at 390 wide.
