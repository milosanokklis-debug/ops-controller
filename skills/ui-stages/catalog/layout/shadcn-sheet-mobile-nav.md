---
id: shadcn-sheet-mobile-nav
title: shadcn/ui Sheet: a side drawer for the mobile nav
source: https://ui.shadcn.com/docs/components/sheet
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A menu that must collapse below the md breakpoint: a menu button opens a left sheet with the same links as the sidebar.

## Example
Own summary of the source page, tokens only.
```tsx
// own summary: the Sheet docs show side top, right, bottom and left; a left sheet fits a menu
export function MobileNav({ links }: { links: { href: string; label: string }[] }) {
  return (
    <Sheet>
      <SheetTrigger className="md:hidden p-2" aria-label="Open menu">Menu</SheetTrigger>
      <SheetContent side="left" className="w-(--size-sidebar)">
        <nav aria-label="Mobile" className="grid gap-1 p-4">
          {links.map((l) => <a key={l.href} href={l.href}>{l.label}</a>)}
        </nav>
      </SheetContent>
    </Sheet>
  )
}
```

## Adapt to another stack
Without shadcn: a dialog element or an inert panel toggled by a button, plus a bottom tab bar where thumbs reach (the fixture shell shows one).

## Anti-patterns
Two different link lists for desktop and mobile; no label on the menu button; a sheet that traps focus without a close control.

## Check
At 390 wide the sidebar is hidden, the menu button opens the same links, and focus returns to the button on close.
