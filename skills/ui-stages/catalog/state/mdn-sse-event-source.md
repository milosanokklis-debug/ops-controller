---
id: mdn-sse-event-source
title: MDN EventSource: server-sent events for live updates
source: https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events
license: CC-BY-SA-2.5
copied: false
read_on: 2026-12-17
---

## When to use
Live feeds, progress, notifications: server pushes, the client only listens.

## Example
Own summary of the source page, tokens only.
```tsx
useEffect(() => {
  const source = new EventSource(STREAM_URL)
  source.onmessage = (e) => setEvents((list) => [...list, JSON.parse(e.data)])
  source.onerror = () => setConnection("reconnecting")
  source.onopen = () => setConnection("live")
  return () => source.close()
}, [])
```

## Adapt to another stack
Needs headers or POST? Use fetch with a ReadableStream. For two-way traffic use WebSocket. Fall back to polling when streams are blocked.

## Anti-patterns
Not closing on unmount (leaked connections); no state for reconnecting; unbounded event list in memory.

## Check
Unmounting closes the stream; a dropped connection shows a reconnecting status and recovers.
