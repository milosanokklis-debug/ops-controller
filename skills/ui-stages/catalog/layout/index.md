# ui-layout catalog

Stage 3 (ui-layout). One line per entry; open an entry only when its summary fits.

- [nextjs-layouts-and-pages](nextjs-layouts-and-pages.md): Folders are route segments; page.tsx makes one public; layout.tsx wraps children and nests.
- [nextjs-layout-file](nextjs-layout-file.md): layout.tsx takes children and params; layouts do not rerender, so read the pathname in a client child.
- [nextjs-root-layout](nextjs-root-layout.md): app/layout.tsx must define html and body; several root layouts are allowed, but crossing them is a full load.
- [nextjs-template](nextjs-template.md): template.tsx wraps its children like a layout but gets a new key per navigation, so state and effects reset.
- [nextjs-route-groups](nextjs-route-groups.md): A (folder) name stays out of the URL; use it to split marketing and app areas, each with its own layout.
- [nextjs-loading](nextjs-loading.md): loading.tsx wraps the page and nested layouts in Suspense; the shared layout stays interactive while the skeleton shows.
- [nextjs-error](nextjs-error.md): error.tsx is a client component that catches errors in its segment; offer retry; global-error.tsx covers the root layout.
- [nextjs-not-found](nextjs-not-found.md): not-found.tsx renders when notFound() is thrown; the root file also answers unmatched URLs; keep it light.
- [nextjs-parallel-routes](nextjs-parallel-routes.md): @folder slots arrive as layout props beside children, each with own loading and error; add default.tsx.
- [nextjs-default-slot](nextjs-default-slot.md): default.tsx renders for a parallel slot that does not match the URL after a reload; return null or notFound().
- [nextjs-active-nav-link](nextjs-active-nav-link.md): A small client component reads the active child segment so a server layout can set aria-current.
- [shadcn-sidebar-app-shell](shadcn-sidebar-app-shell.md): SidebarProvider holds state; Sidebar has header, content, footer; SidebarInset holds the page.
- [shadcn-blocks-page-template](shadcn-blocks-page-template.md): Blocks are copy-in page layouts (dashboard-01, login-03): add by CLI, then use tokens.
- [shadcn-sheet-mobile-nav](shadcn-sheet-mobile-nav.md): Sheet extends Dialog and slides in from a chosen side; the sidebar uses one on mobile.
- [shadcn-resizable-split-layout](shadcn-resizable-split-layout.md): Resizable panel group, panel and handle build keyboard-accessible split views.
- [shadcn-navigation-menu-topbar](shadcn-navigation-menu-topbar.md): NavigationMenu: a trigger opens a group of links; for site headers.
- [shadcn-scroll-area-panel](shadcn-scroll-area-panel.md): ScrollArea gives consistent scrollbars; size it with a class, add a ScrollBar for horizontal scroll.
- [shadcn-breadcrumb-trail](shadcn-breadcrumb-trail.md): BreadcrumbList, Item, Link, Page, Separator and Ellipsis show the path; the current page is not a link.
- [mdn-container-queries](mdn-container-queries.md): container-type: inline-size plus a name lets @container rules and cqw units adapt a card to its space.
- [mdn-subgrid](mdn-subgrid.md): grid-template-columns or rows: subgrid lets a nested grid use the parent's tracks and inherit its gap.
- [mdn-grid-template-areas](mdn-grid-template-areas.md): Name items with grid-area, draw the layout in strings, and redraw only the strings at each breakpoint.
- [mdn-position-sticky](mdn-position-sticky.md): sticky needs an inset like top; it sticks in the nearest scrolling ancestor.
- [mdn-dynamic-viewport-units](mdn-dynamic-viewport-units.md): dvh follows the mobile browser bars; svh is smallest, lvh largest; keep a vh fallback.
- [mdn-safe-area-env](mdn-safe-area-env.md): env(safe-area-inset-bottom, 0) gives the distance to the safe area; add it to fixed bars' padding.
- [mdn-auto-fit-card-grid](mdn-auto-fit-card-grid.md): repeat(auto-fit, minmax(min, 1fr)) packs the columns that fit; auto-fit drops empty tracks.
- [mdn-media-query-ranges](mdn-media-query-ranges.md): Write base styles for small screens, then add (width >= 30em) range queries; <= and >= are inclusive.
- [tailwind-responsive-breakpoints](tailwind-responsive-breakpoints.md): Unprefixed is mobile; sm, md, lg add min-width rules; max-* adds ranges.
- [tailwind-grid-columns](tailwind-grid-columns.md): grid-cols-N is equal columns; grid-cols-subgrid adopts parent tracks; grid-cols-(--x) reads a var.
- [tailwind-content-max-width](tailwind-content-max-width.md): max-w-3xl to 7xl map to --container-* variables; container needs mx-auto and padding.
- [wai-breadcrumb-pattern](wai-breadcrumb-pattern.md): Wrap the trail in a nav landmark with a label; mark the link to the current page with aria-current=page.
- [wai-landmark-regions-page-template](wai-landmark-regions-page-template.md): Mark regions with header, nav, main, aside, footer; label each nav when several.
- [wai-skip-link](wai-skip-link.md): A skip link is the first focusable control, visible at least on focus, and moves focus to the main content.
