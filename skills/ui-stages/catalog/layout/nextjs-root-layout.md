---
id: nextjs-root-layout
title: Next.js root layout: html and body, once, plus multiple root layouts
source: https://nextjs.org/docs/app/api-reference/file-conventions/layout
license: MIT
copied: false
read_on: 2026-12-17
---

## When to use
Setting up the app shell frame: language, fonts, theme class, tokens stylesheet. Choose several root layouts only when two areas share nothing.

## Example
Own summary of the source page, tokens only.
```tsx
// app/layout.tsx (own summary)
import "./tokens.css"

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-background text-foreground">{children}</body>
    </html>
  )
}
```

## Adapt to another stack
A single HTML entry file does this job elsewhere: index.html with a root element, the tokens stylesheet and the language attribute.

## Anti-patterns
A second root layout for a small difference (use a route group layout instead); head tags written by hand; no lang attribute.

## Check
html has lang, the tokens stylesheet is imported once here, and crossing root layouts is known to be a full load.
