---
id: shadcn-navigation-menu-topbar
title: shadcn/ui NavigationMenu: a top bar with dropdown groups
source: https://ui.shadcn.com/docs/components/navigation-menu
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Marketing sites and docs with a header menu. Not for dense app navigation, where the sidebar fits better.

## Example
Own summary of the source page, tokens only.
```tsx
// own summary of the NavigationMenu docs
export function TopNav() {
  return (
    <NavigationMenu>
      <NavigationMenuList className="gap-2">
        <NavigationMenuItem>
          <NavigationMenuTrigger>Product</NavigationMenuTrigger>
          <NavigationMenuContent className="grid gap-2 p-4">
            <NavigationMenuLink href="/features">Features</NavigationMenuLink>
          </NavigationMenuContent>
        </NavigationMenuItem>
      </NavigationMenuList>
    </NavigationMenu>
  )
}
```

## Adapt to another stack
Elsewhere: a nav element with a list and disclosure buttons. Framework links go in through the link's render prop.

## Anti-patterns
Hover-only menus; a top bar menu that does not collapse on mobile; more than two levels.

## Check
Every trigger opens by keyboard and the bar collapses into the mobile nav.
