---
name: code-graph
description: >
  Orient in a codebase from its graphify code graph (graphify-out/) instead of grepping around: query it with a
  token budget for callers, paths and the code behind a question. The coder builds or refreshes the graph; read-only
  agents only query it. Offline only.
---

# code-graph

graphify (pinned CLI, installed by the kit's `./setup.sh`) parses the repo's code locally with tree-sitter into
`graphify-out/graph.json`. A budgeted query returns the relevant symbols with `file:line`, usually for fewer tokens
than a round of Grep and Read.

## Query (any agent)

Only when `graphify-out/graph.json` exists at the repo root:

- `graphify query "<question>" --budget 1500`: the nodes and edges that answer it, each with its file and line.
- `graphify path "<A>" "<B>"`: how two symbols connect. `graphify explain "<symbol>"`: a symbol and its neighbours.
- Exit 3 means the name is ambiguous: use the full name the query printed.

Then read only the lines it points to. The graph is a map: confirm what you report in the code itself. Do not read
`graphify-out/GRAPH_REPORT.md` whole (tens of thousands of tokens on a real repo). No graph: search as usual and do
not build one unless you are the coder.

## Build or refresh (coder only)

At the start of a task in a repo with more than a few dozen source files:

1. Keep it out of git first: `grep -qx 'graphify-out/' "$(git rev-parse --git-path info/exclude)" || echo 'graphify-out/' >> "$(git rev-parse --git-path info/exclude)"`. Never commit graphify-out/.
2. `GRAPHIFY_BACKEND=none graphify update .` (about 10 s on a mid-size repo; incremental after that).

## Never

- `graphify install`, `graphify claude install`, `graphify hook install`: they edit CLAUDE.md files and add hooks.
- `graphify extract` without `--code-only`, or any command without `GRAPHIFY_BACKEND=none`: graphify picks up
  any provider key it finds and sends docs to that provider, or labels through `claude -p` on Opus.
- `graphify prs`, `--triage`, `--dedup-llm` or anything "Cloud": they call models or a hosted service.
