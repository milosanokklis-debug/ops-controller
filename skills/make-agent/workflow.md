# make-agent: one workflow

Read this when the job asks for a workflow: several roles that hand work to each other in a set order, like the
five UI stages (`skills/ui-stages/SKILL.md`) or the ui-forge roles (`agents/ui-forge*.md`). Everything in
`SKILL.md` still holds; this file says what changes.

## One workflow, not two agents
A workflow is one job when every role reads what an earlier role wrote and the roles share one rule book. Roles
that never hand off to each other are two unrelated agents: build the first the handoff names and ask
BigBossSteven (`opsctl job ask`) about the rest, as for any second agent.

## Steps (the same six, for the whole workflow)
1. **Research note.** One note for the workflow: what it makes, who starts it, and two or three public pipelines
   of the same kind (links, licence, what to take and what to leave).
2. **Simplest kind, per role.** Each role is registered by its own kind (`SKILL.md` step 2): a role that owns a hub
   job end to end is a Builder (the UI stages, one job each); a role started by another role with `Agent(...)` is a
   subagent (the ui-forge director, critic and the rest under the ui-forge Builder). A workflow with one starting
   Builder and subagents under it is simpler than one Builder per role; pick it unless each role must run alone.
3. **Definitions.** The shared rule book first: render `templates/workflow.md.tmpl` into `skills/<workflow>/SKILL.md`
   with `string.Template`: `$name`, `$description`, `$roles` (the role names in order, comma separated),
   `$role_rows` (one table row per role: order, role, kind, reads, writes) and `$ledger` (the hand-off file, like
   `design/STAGES.md`). Then fill each `<...>` line:
   - the ledger: the one file each role reads and appends to; no role reads another role's chat or job;
   - the missing-input rule: a role builds the smallest missing piece instead of blocking;
   - the stop rules: when each role is done and which call says so, the most rounds a reviewer role may send work
     back, and `opsctl job ask` / `opsctl job flag set --kind devops` as in any agent.
   Then one `agents/<role>.md` per role from `templates/agent.md.tmpl` (`SKILL.md` step 3), each with the workflow
   skill in its `skills:` line and its First action.
4. **Register** each role by its kind (`SKILL.md` step 4), and the workflow skill where the roles load it. Every role
   gets its personal-planner card: a Builder the hub can start gets a `job` run rule, a subagent a `none` rule that
   says "a helper started by <parent>".
5. **Tests and a dry run.** One test per role from `templates/test_agent.py.tmpl`, and
   `tests/test_<workflow with _>_workflow.py` from `templates/test_workflow.py.tmpl` (rule book frontmatter, the roles
   table in order, the ledger and stop rules, each role's definition loading the workflow). The dry run renders the
   workflow and two throwaway roles in a temp dir and runs the rendered test there (see `tests/test_agent_maker.py`);
   nothing is written under the repo's `agents/` or `skills/`.
6. **Checklist table.** One table per role in the PR body, as `SKILL.md` step 6.
