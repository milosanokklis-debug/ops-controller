---
id: react-error-boundary-class
title: React error boundary: catch render errors and show a fallback
source: https://react.dev/reference/react/Component
license: CC-BY-4.0
copied: false
read_on: 2026-12-17
---

## When to use
Around a widget that may throw while rendering, so one failure does not blank the page.

## Example
Own summary of the source page, tokens only.
```tsx
class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false }
  static getDerivedStateFromError(): State { return { hasError: true } }
  componentDidCatch(error: unknown, info: ErrorInfo) { report(error, info.componentStack) }
  reset = () => this.setState({ hasError: false })
  render() {
    return this.state.hasError ? this.props.fallback(this.reset) : this.props.children
  }
}
```

## Adapt to another stack
Hooks have no boundary API: write the class once or use a small library. Vue has onErrorCaptured, Svelte has error boundaries via svelte:boundary.

## Anti-patterns
One boundary at the root only; relying on it for event-handler errors; a fallback with no reset.

## Check
Throwing in a child shows the fallback with a Retry that re-renders the child.
