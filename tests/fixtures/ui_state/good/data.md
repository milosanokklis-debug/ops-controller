# Data

| screen | source | owner | loading | empty | error |
|---|---|---|---|---|---|
| /projects | server component fetch | app/projects/page.tsx | app/projects/loading.tsx | empty-state card | app/projects/error.tsx |
| /projects/new | server action createProject | NewProjectForm | pending button | none | field errors from zod |
| /activity | TanStack Query poll | ActivityFeed | skeleton rows | empty-state card | alert with retry |
