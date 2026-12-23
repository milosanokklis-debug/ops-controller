# A direction from the reference library

## The file
`design/direction.md` holds one direction. Later stages follow it.

```markdown
# Direction

Brief: <page, audience, content and mood in one line>
Page type: <page type>
Signature: <the one memorable move>
Search cost: <tokens: output characters / 4, plus width x height / 750 per image>

| part | id | take | why |
|---|---|---|---|
| layout | <id> | <the proportion or idea taken> | <the fact in the brief it serves> |
| navigation | <id> | <take> | <why> |
| colors | <id> | <light or dark scheme, and any change> | <why> |
| components | <id> | <which components> | <why> |
| motion | <id> | <what moves, and when> | <why> |
```

`opsctl ui-lib check-direction design/direction.md --project <name>` prints `ok` or each problem. `Page type` is a
`uses` value of [FORMAT.md](library/FORMAT.md). Layout, navigation and colors come from three different sites that no
other project picked in the last 90 days. Components and motion may be `none` with a why, may have several rows and may
repeat.
