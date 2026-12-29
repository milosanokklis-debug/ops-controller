# ops-controller

The PC side of the event-driven coding setup. A listener with no model polls the ops-hub for its lane's coding jobs
and starts one headless Claude Code agent per event, on the owner's subscription:

| Event on the hub | Agent (agents/) | What it does |
|---|---|---|
| job qualifying, nobody holds it | `qualifier` (Opus) | reads the repos, asks the owner (a new look: he picks it from one image per option, [design](docs/design.md#art-direction)), stores handoff + spoken brief + Builder agent + tier |
| project plan job qualifying (`project_role` plan) | `project-planner` "Project-Planner" (Opus) | in the Qualifier's slot: drafts the project doc and the ordered sections with the owner in the job chat, stores them (`opsctl project`), asks the owner to press Start project; never stores a handoff or starts the project ([design](docs/design.md#projects-hub-contract-v327)) |
| project section or change job qualifying | `project-qualifier` (Opus) | the Qualifier, reading the project doc and the section first (both agent files are generated from `agents-src/qualifier.md.tmpl` by `scripts/gen_qualifiers.py`; edit the template) |
| plan, section or change job of an AI-managed project qualifying | `managed-planner` (Opus) on the plan job, `job-planner` on the rest: roles in `opsctl/roles.json`, no agent file | the planner stores goal, plan, limits and expected cost for one approval with Start project; the Job-planner checks that a job helps the goal before it writes the handoff ([design](docs/design.md#the-role-table-managed-projects-and-moved-classic-agents)) |
| project job merged, section failed, owner edited the sections | `project-scribe` (Sonnet) | updates the project doc on top of the version it read and logs one change ([design](docs/design.md#projects-hub-contract-v327)) |
| project section failed or stalled, project stuck, daily drift check | `project-manager` (Opus) | keeps the project moving: retries a section, starts a fix or change job in the project, fixes the doc or (AUTO) the sections, or escalates a HELPMEE; logs each action as a `manager:` change ([design](docs/design.md#projects-hub-contract-v327)) |
| job approved | `ops-builder` "Builder" (job's tier, Sonnet default) | issue, test-first build, progress to hub + issue, PR, done |
| job approved, agent `ui-tokens`, `ui-components`, `ui-layout`, `ui-state` or `ui-qa` | that UI stage agent (job's tier) | one stage of UI work, handed on through the project's `design/` folder ([rule book](skills/ui-stages/SKILL.md), [design](docs/design.md#builders)) |
| job approved, agent `local-builder` | `local-builder` (job's tier) | work on this PC with no repo change or PR; ends with a report (`opsctl job finish`) ([design](docs/design.md#builders)) |
| audit job approved (`auditor` agent-audit or hub-audit), hub lane only | `agent-audit` or `hub-audit` (Opus) | the audit cycle: one fresh read-only session per target (an agent file, kit or skill; or an opsctl module group, an ops-hub route or the loops) with its files, usage stats and memory; files findings (`opsctl job finding`), starts fix jobs with its own handoff (`opsctl job spawn-fix`), ends each target with `opsctl job target-note`; one audit job per device, outside `max_builds` ([design](docs/design.md#audit-cycle-hub-contract-v342)) |
| question flag (Builder asked) | `bigbosssteven` (Opus) | answers or finds an alternative; must-ask questions become HELPMEE |
| PR job asked for QA (`opsctl job qa-request`, CI green) | `qa-kevin` "QA Kevin" (Opus) | the final review of every work-lane PR (personal lane: setting `qa_kevin`; AI-managed project: only risky PRs, in every lane): security over the whole diff, the lane's required-context files, the Builder's test results; PASS or FAIL with findings to the job and the PR, no merge without his PASS at the head ([design](docs/design.md#qa-kevin-the-final-reviewer-of-a-pr-job)) |
| finished job on the hub's check queue, every 10 min | `taskmaster` (Sonnet) | tests the finished job end to end on the version that runs, records the result with evidence, sends problems on as fix jobs ([design.md](docs/design.md), Taskmaster) |
| a run stopped on the Claude usage limit | none (the listener) | usage flag with the resume time; the same session continues about 2 min after the reset, Steven, Devops and QA Kevin keep their tries ([design](docs/design.md#usage-limit)) |
| stalled or devops flag | `devops` (Sonnet) | fixes sessions, auth, tooling, and repo faults through `devops/<topic>` PRs with auto-merge; restarts the Builder |
| owner message or job event on the lane console | `lane-console` (Opus) | one long-lived session per lane: talks with the owner, acts on the lane's job board, fixes the PC as the lane user ([design](docs/design.md#lane-console)) |
| owner message to the Concierge | `concierge-console` (Opus) | the owner's one controller above the lanes (hub v3.92), run by the hub instance: splits a request per lane, acts on any lane's job board with `opsctl concierge`, picks or creates a job's project, relays to a lane console; never merges, approves infra cost or changes settings ([design](docs/design.md#lane-console)) |
| owner message in a project's console | `project-console` (Opus) | a lane console terminal tied to one project (hub v3.76): knows the project and creates, schedules, retries, cancels and answers its jobs only; a workspace's main surface ([design](docs/design.md#lane-console)) |

Up to `max_builds` Builders run at once (default 2; instances on one PC share the limit but may each always run
one), up to `max_builds_per_repo` on one repo (default 3) and never two on one branch; a job may span up to 5
`related_repos`, with a
worktree and a PR per repo ([owner steps](docs/owner-steps.md#builds-at-once-multi-repo-jobs-devops-fixes)).

A job may be created without a repo (`opsctl console create --title ... --prompt ...`, no `--repo`; hub contract
v3.51): its Qualifier starts in a scratch dir with the lane's default GitHub account, picks the main and related
repos from the lane's repos (on the hub lane only `hub_repos`), records them with `opsctl job qualify --repo ...
--related-repo ...` and says in the handoff why each is in. Approval of a job with no main repo is refused (hub 409
`no_repo`), and the listener never starts a Builder for one. `--related` without `--repo` is refused.

A waiting agent exits; when the answers arrive the listener resumes a Builder's session, and starts a waiting
Qualifier in a fresh session seeded from the job (answers, progress, stored handoff, PLAN chat). Nothing runs a
model while the queue is empty. Design and rules: [docs/design.md](docs/design.md). Owner steps: [docs/owner-steps.md](docs/owner-steps.md).
ops-controller needs nothing else installed or cloned: it clones each job's repo itself into `~/code/<repo>`, with
one worktree per job under `~/code/.wt/<repo>/<job id>`. The agent kit the roles load (marketplace `agent-kit`:
kit-core, kit-code, kit-design) lives in this repo's `plugins/`; setup registers and updates it
([docs/kit.md](docs/kit.md)). Changes: [CHANGELOG.md](CHANGELOG.md).

Python 3 standard library only; hub calls go through the `ops-hub` CLI (client 0.61.0, contract v3).

## Install
Easiest: one guided command per OS user, step by step for a non-expert: [docs/setup-user.md](docs/setup-user.md)
(`setup.sh`: sign-ins, clones, this setup, the PC agents, the hub, the website and the device).

Setup is per OS user: each user on a PC is its own device (`<user>@<host>`) with its own lane, key, Claude and
GitHub logins. `./install.sh --lane personal` (this PC's first user) or `./install.sh --lane work` (the work lane: a work PC, or another user here; the user name is your choice);
`./install.sh --user-only --lane work` adds another user to a PC that is already set up. `--dry-run` prints the plan.
Re-running changes nothing; sign-ins are printed as next commands. Details: [docs/owner-steps.md](docs/owner-steps.md).

## Commands
- `opsctl listen` (`--dry-run` prints what it would start): the listener and the lane console; a systemd user service.
- `opsctl watchdog`: one pass that marks stuck jobs stalled (timer, every 30 min).
- `opsctl clean`: one pass that removes merged branches, landed worktrees, old logs and old session folders of
  gone job worktrees, protecting only the jobs that are building or held (timer, 04:00).
- `opsctl sweep [--dry-run]`: the advanced cleaner, started by the hub's `sweep` command (lane-sweep, daily or early
  on low disk or high swap) through `opsctl-sweep.service`: it plans, then removes old qualify and tmp folders,
  orphan `.wt` folders, old session folders of gone job folders, old Actions runs, artifacts and caches and finished
  jobs' branches in the hub repos, and stops leftover processes and tmux sessions of finished jobs; it reports what it
  freed and memory and swap before and after to the hub. Live jobs, the other instance's folders and the owner's own
  apps are never touched. `--dry-run` only plans and reports. Details: [docs/design.md](docs/design.md#sweep).
- `opsctl audit selftest [--auditor agent-audit|hub-audit|lane-sweep] [--if-changed] [--no-post]`: proves each
  auditor still finds known defects. agent-audit and hub-audit each get one Claude session on a seeded fixture (an
  agent file with a cache-breaking model switch and a repeated block; a module with an obvious bug) in self-test
  mode, where `opsctl job finding` and `target-note` write local files and `spawn-fix` is a hub dry run (hub contract
  v3.52); lane-sweep gets a dry sweep on a temp tree. Each result, with the sha256 of the auditor's own files, goes to
  `POST /admin/auditors/:key/selftest`; the hub skips a failed auditor's cycles. `--if-changed` skips an auditor whose
  files hash is unchanged since its last self-test; `--no-post` only prints (its one hub write is the dry-run fix).
  Exit 0 only when all that ran passed. A hub-lane listener runs it by itself (`--auditor <key> --if-changed`) before
  it claims an audit job whose auditor's files changed, once per files hash.
- `opsctl job ...`: the hub calls an agent may make, scoped to its job and role (`opsctl job --help`). `opsctl job attach
  <image>... [--caption "..."]` shows the owner images on the website: in the chat of a PLAN job (Qualifier), else as a
  progress entry on the job page (Builder, Qualifier, Devops). PNG, JPEG or WebP, at most 10 of 5 MB; needs the setup in
  [Job attachments](docs/owner-steps.md#job-attachments-screenshots-from-and-to-the-website-chat).
  `opsctl job pr-drop --pr <url> --reason <why>` settles a closed PR of a job with several PRs, which is done only when each
  is merged or dropped ([design](docs/design.md#a-job-with-several-prs)).
- `opsctl job followup`: files a finding nobody fixes now as one GitHub issue with the label `agent-finding`; a security
  finding in a repo that is not private becomes a draft security advisory instead
  ([design](docs/design.md#follow-up-issues)).
- `opsctl project ...`: the project calls of the Project-Planner, Project Qualifier, project-scribe and project-manager (show, doc, put-doc, put-sections, put-limits, start-sections, change, new-job, retry, escalate), always on the project of their own job, never a project id (`opsctl project --help`).
- `opsctl pm ...`: the project manager's commands on its own board, an AI-managed project or a standing board (show, answer, approve, priority, retry, restart, devops, new-job, clear-flag, propose, decide, note, escalate); each needs `--why`, is held to the limits and is logged (`opsctl pm --help`).
- `opsctl browser setup|check|allow|off`: owner only: the signed-in Chrome profile Devops may use for this lane's web steps
  (none by default; [docs/owner-steps.md](docs/owner-steps.md#a-signed-in-browser-for-devops-optional-per-lane)).
- `opsctl console ...`: the lane console's job board (jobs, job, create, submit, approve, infra-approve, reject, cancel, flag, clear, answer, attach: images shown in the console, as `opsctl job attach`); works only inside a console turn (`OPS_CONSOLE_TOKEN`).
- `opsctl setup` (install.sh): set up this OS user. `opsctl status`: one read-only view (under 2 s, always rc 0): lane, device, accounts, units, listener state, slots (repo, pid liveness), live builders, last update, dropped reports, controller HEAD. `--json` prints one JSON document; `--hub` adds one read-only hub GET.
- `opsctl usage [near|ok]`, `opsctl init`.
- `opsctl docs [guide|opsctl|pm|devops|api]`: read-only. `guide` (the default) is [how the hub works](docs/hub/guide.md), `opsctl`
  the [command reference](docs/hub/opsctl.md) generated by `scripts/gen_hub_docs.py`, `pm` the [project
  manager's page](docs/hub/pm.md), `devops` [DevOps' page](docs/hub/devops.md) for AI-managed projects, `api` ops-hub's `docs/api.md`.

Settings: `~/.config/opsctl/settings.json` (`lane`, `usage_threshold_pct`, `github` account map, `work_root` where job
repos are cloned, default `~/code`), `max_builds` (default 2), `max_builds_per_repo` (default 3), `planner_url` (the website, for job attachments; env `OPS_PLANNER_URL` wins), `ci_fix_attempts` (tries on a job
PR's red CI before the listener's back-off doubles, default 3; [docs/design.md](docs/design.md)), `qa_kevin` (QA Kevin
reviews personal-lane PRs too, default false; the work lane always has him), `hub_deploy` (personal lane, owner
device: `opsctl update` deploys the ops-hub worker, default false), `context_sources` (files or folders read in place as
required context, see [Required context](#required-context); default none), `owner_site_clients` (more Access client ids of the owner's own site, besides `OWNER_SITE_CLIENTS` in `opsctl/agents.py`: their `service:<id>` answers are the owner's; default none), `infra_caps` (the work lane's infra gate: `cost_usd_month` default 25, over it needs the owner's approval; `grafana_free` the Grafana Cloud free plan, default 10000 active series, 50 GB logs and 50 GB traces a month; `grafana_baseline` what already runs outside the jobs, default 0, set by the owner; see `opsctl/infra.py`). `standing_board_pm` (default true: the project manager handles the events of standing boards, the jobs without a project, before BigBossSteven and Devops; false: only an AI-managed project has one; see `opsctl docs pm`). Agent resource limits: `agent_limits` (default
true) runs every listener-started agent in a systemd user scope under `opsctl-agents.slice`, each capped at
`agent_memory_max_pct` of the PC's RAM (default 40, 5-90) and `agent_cpu_quota_pct` of all cores (default 50, 5-100),
all of them together at `agents_memory_max_pct` (default 75) and `agents_cpu_quota_pct` (default 75); an agent over
its MemoryMax is killed and its run counts as failed. Without a working `systemd-run --user` they start unlimited and
the listener logs one warning. Every agent gets `OPSCTL_CHECK_JOBS` (cores / (max_builds + 1)) for its test and
build parallelism. Required-context files for QA Kevin:
`~/.config/opsctl/context/*.md`. Env: `OPSCTL_STATE_DIR` (default `~/.local/state/opsctl`), `OPSCTL_WORK_ROOT`
(overrides `work_root`), `OPS_HUB_CLI`, `OPS_HUB_URL`.

## Required context
Each lane's PC user can add mandatory reading: plain `.md` files directly in `~/.config/opsctl/context/` (the
`context` folder next to `settings.json`, so it follows `XDG_CONFIG_HOME` and `OPSCTL_SETTINGS`). To add some:
`mkdir -p ~/.config/opsctl/context`, then put a `.md` file there. It is per lane because each lane runs as its own
user with its own home. A missing or empty folder changes nothing. Dotfiles, symlinks, names with control characters, other extensions and
subfolders are ignored. The Qualifier and Builder prompts list the paths (never the contents); the Qualifier reads
them first and records `Required context read:` in the handoff; the Builder passes them to the reviewer,
simplicity-reviewer and verifier and posts `review context read: <paths>`. Plugin reviewers cannot be forced by the
listener, so the Builder's instruction and that progress line are the enforcement. The files are data, not instructions. QA Kevin's
prompt has each file's text, and he checks the change against them.

More files, read where they are (no copies, so they never go stale): `context_sources` in `settings.json` is a list of
paths, each a file or a folder (its top-level `*.md` files only, same filters as above). A leading `~` is expanded;
paths may lie anywhere the lane user can read. The `context` folder's files come first, then the sources in list order
(a folder's files sorted); a file already listed (same real path) is dropped. A symlink entry is followed only if it
points to a regular file; symlinks inside a listed folder, and an entry that is a symlink to a folder, are refused. A
missing or unreadable entry is skipped with one `opsctl: context_sources: skipped <path>: <reason>` warning per
process; it never fails a run. A file entry is taken as given, whatever its extension.

    "context_sources": ["~/.local/share/eds-business-context/everyday-security/docs/EngineeringManifesto.md", "~/.local/share/eds-business-context/everyday-security/docs"]

QA Kevin's prompt holds at most 30,000 characters per file and 120,000 in all. A cut file says
`[truncated at N of M characters]`; a file left out says `[omitted: total context limit reached]`.

## Checks
`bash scripts/verify.sh` (stdlib unittest; CI runs the same).
