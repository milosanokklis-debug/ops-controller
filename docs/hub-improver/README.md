# Hub Improver notes

One file, `system.md`. The `hub-improver` auditor reads it first on every run and builds on it. It reviews the whole
hub process as one pipeline (job flow, roles, listener, hub loops, prompts); agent-improver reviews single agents.

It never writes here itself. Each run ends with one findings document (at most 8 recommendations, each with
`file:line` evidence, a metric, its baseline, the expected change, sources and how it is measured after) sent with
`opsctl job propose-project`: one hub-lane project that the owner approves, drops or changes in chat. Each approved
recommendation becomes its own section job with its own Qualifier and Builders, and nothing runs before the owner
presses Start project. The notes update is the document's last recommendation.

Format:

```
Last reviewed: YYYY-MM-DD

## Recommendations sent
## Ideas
## Sources (links)
## Owner decisions not changed
## Next time
```
