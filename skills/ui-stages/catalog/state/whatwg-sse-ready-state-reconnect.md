---
id: whatwg-sse-ready-state-reconnect
title: HTML Standard server-sent events: readyState, retry and Last-Event-ID
source: https://html.spec.whatwg.org/multipage/server-sent-events.html
license: CC-BY-4.0
copied: false
read_on: 2026-12-17
---

## When to use
Designing the status UI of a live stream and what the server must send to allow resuming.

## Example
Own summary of the source page, tokens only.
```tsx
const LABEL = { 0: "Connecting", 1: "Live", 2: "Disconnected" } as const

function ConnectionBadge({ source }: { source: EventSource }) {
  return <span role="status">{LABEL[source.readyState as 0 | 1 | 2]}</span>
}
```

## Adapt to another stack
Same states exist in other stream clients: connecting, open, closed. Map each to one visible badge.

## Anti-patterns
Treating CLOSED as retrying (the browser will not reconnect after a fatal error); events with no id so nothing can resume.

## Check
A wrong content type or a non-200 response leads to a Disconnected badge and a manual reconnect action.
