import * as React from "react"

// variants map to semantic classes only
const variants = {
  primary: "bg-primary text-primary-foreground hover:bg-primary/90 focus-visible:ring-ring active:bg-primary/80 disabled:opacity-50",
  secondary: "bg-secondary text-secondary-foreground hover:bg-secondary/80 focus-visible:ring-ring active:bg-secondary/70 disabled:opacity-50",
  destructive: "bg-destructive text-destructive-foreground hover:bg-destructive/90 focus-visible:ring-ring active:bg-destructive/80 disabled:opacity-50",
}

export function Button({ variant = "primary", ...props }: { variant?: keyof typeof variants } & React.ComponentProps<"button">) {
  return <button className={`rounded-md px-4 py-2 transition-colors ${variants[variant]}`} style={{ borderWidth: "var(--border-width)", padding: "theme(spacing.2)" }} {...props} />
}
