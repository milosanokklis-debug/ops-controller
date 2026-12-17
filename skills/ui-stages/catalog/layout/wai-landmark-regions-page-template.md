---
id: wai-landmark-regions-page-template
title: WAI landmark regions: header, nav, main, aside, footer as the page template
source: https://www.w3.org/WAI/tutorials/page-structure/regions/
license: none found
copied: false
read_on: 2026-12-17
---

## When to use
The base template of every page, and the way to check a new layout for structure.

## Example
Own summary of the source page, tokens only.
```tsx
// own summary of the WAI page structure tutorial
export function Page({ children }: { children: React.ReactNode }) {
  return (
    <>
      <header className="p-4">{/* logo, search */}</header>
      <nav aria-label="Main" className="p-4">{/* links */}</nav>
      <main className="p-6">{children}</main>
      <aside aria-label="Related" className="p-4">{/* related */}</aside>
      <footer className="p-4">{/* legal */}</footer>
    </>
  )
}
```

## Adapt to another stack
The same elements in every stack; in design tools name frames after the regions.

## Anti-patterns
Div soup with no landmarks; two unlabelled navs; the main content split across several main elements.

## Check
Every route in design/routes.md has a main, and each nav has a distinct label.
