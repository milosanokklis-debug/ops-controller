---
id: dark-next-themes-provider
title: Dark mode in Next.js with next-themes: attribute and system
source: https://github.com/pacocoursey/next-themes
license: MIT
copied: true
read_on: 2026-12-17
---

## When to use
A Next.js app needs a theme toggle with no flash and a system option.

## Example
From the next-themes README (MIT, Paco Coursey), shortened:
```jsx
import { ThemeProvider } from 'next-themes'

export default function Layout({ children }) {
  return (
    <html suppressHydrationWarning>
      <head />
      <body>
        <ThemeProvider>{children}</ThemeProvider>
      </body>
    </html>
  )
}
```
`attribute` defaults to `data-theme`; `attribute="class"` writes a class for Tailwind. `enableSystem` and `defaultTheme='system'` follow the OS.

## Adapt to another stack
Match the attribute to the selector `tokens.css` uses (`.dark` or `[data-theme=dark]`); `ui_tokens.py` emits both.

## Anti-patterns
Reading the theme in a server component (it is client state). Forgetting `suppressHydrationWarning`.

## Check
Toggle in the UI: `<html>` gets the class or attribute and the tokens change.
