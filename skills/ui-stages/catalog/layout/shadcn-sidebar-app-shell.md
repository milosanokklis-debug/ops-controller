---
id: shadcn-sidebar-app-shell
title: shadcn/ui Sidebar: provider, panel and inset content as the app shell
source: https://ui.shadcn.com/docs/components/sidebar
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
A signed-in app with a persistent side menu: collapsible to icons or off-canvas, floating or inset variants.

## Example
Own summary of the source page, tokens only.
```tsx
// own summary of the shadcn/ui Sidebar docs
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <SidebarProvider>
      <AppSidebar />
      <SidebarInset>
        <header className="flex items-center gap-2 p-4">
          <SidebarTrigger />
        </header>
        {children}
      </SidebarInset>
    </SidebarProvider>
  )
}
// style: :root { --sidebar-width: var(--size-sidebar); }
```

## Adapt to another stack
Without shadcn: a grid with a sidebar column and a main column, a toggle button, and a drawer on small screens (see the sheet mobile nav entry).

## Anti-patterns
A fixed sidebar width written in px in the component; a second sidebar state copied in the page; no keyboard toggle.

## Check
Width and colors come from sidebar tokens, the trigger toggles the panel, and the main area scrolls on its own.
