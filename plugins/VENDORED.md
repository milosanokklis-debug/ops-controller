# Vendored skills

Copied from upstream on 2026-10-23 and committed under plugins/ (this folder). The whole kit moved here from its former repo at commit ded6a716c091 (docs/kit.md); the folders are byte for byte that commit's, except the 0.21.0 version bump and the kit-core supervise hook's hub-session change. To update one, copy the upstream folder at a new commit over it by hand and update this table.

| Skill | Plugin | Upstream | Commit |
|---|---|---|---|
| find-skills | kit-core | [vercel-labs/skills](https://github.com/vercel-labs/skills/tree/a80e4c9d12d6/skills/find-skills) | a80e4c9d12d6 |
| shadcn | kit-design | [shadcn-ui/ui](https://github.com/shadcn-ui/ui/tree/e55b60b1014c/skills/shadcn) | e55b60b1014c |
| emil-design-eng | kit-design | [emilkowalski/skills](https://github.com/emilkowalski/skills/tree/2d228630ba14/skills/emil-design-eng) | 2d228630ba14 |
| ponytail-review | kit-code | [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail/tree/09c434ab73ca/skills/ponytail-review) | 09c434ab73ca |
| ponytail | kit-code | [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail/tree/7801d061243d/skills/ponytail) (MIT, LICENSE in the folder) | 7801d061243d |

Adapted (kit-owned, derived from an upstream skill):

- **caveman-report** (kit-code): the report-writing rules of `skills/caveman` from [JuliusBrussee/caveman@1e91f13](https://github.com/JuliusBrussee/caveman/tree/1e91f1306d602d4ca23618701b1185575ae1869b/skills/caveman), Apache-2.0 (LICENSE, LICENSE-MIT and NOTICE copied into the folder; the change is stated in the skill). Modes, slash commands and hooks removed, the drop-articles and fragment rules replaced by complete sentences; the kit's REPORT labels kept.

Pinned or fetched instead of vendored (not synced by `sync`):

- **graphify** CLI (kit-code's `code-graph` skill): PyPI `graphifyy==0.9.108` ([Graphify-Labs/graphify@52cb282](https://github.com/Graphify-Labs/graphify/tree/52cb28218eea0c68d80a9f4b2ae102d2fa63e267)), Apache-2.0, installed by `opsctl setup`'s tools step as a uv tool (`KIT_TOOLS` in opsctl/setup.py). The CLI only: its `graphify install` skill and hooks are not used. The former repo's `.claude/settings.json` set `GRAPHIFY_BACKEND=none` for its own sessions.
- **session-report**: pinned in `.claude-plugin/marketplace.json` to [anthropics/claude-plugins-official@a7ba5b9](https://github.com/anthropics/claude-plugins-official/tree/a7ba5b93db0c7c8d17f3f1d25853adca79598a1a/plugins/session-report), Apache-2.0. No hooks.
- **differential-review**: pinned in `.claude-plugin/marketplace.json` to [trailofbits/skills@149d7b2](https://github.com/trailofbits/skills/tree/149d7b21f4067765b82e67029730b42d228ef4b4/plugins/differential-review), CC-BY-SA-4.0 (installed from upstream, not copied). No hooks.

- **vercel-react-skills** (react-best-practices, composition-patterns, react-view-transitions): listed in this kit's `.claude-plugin/marketplace.json`, pinned by `sha` to [vercel-labs/agent-skills@1a2c79d](https://github.com/vercel-labs/agent-skills/tree/1a2c79d4e6c4a2283dc2c614b6538cbe1ed5ca62), MIT. Same pattern as taste-skill and gsap-skills.
- **writing-guidelines** and **web-design-guidelines**: not part of this marketplace. The former repo's own setup fetched them into its `.claude/skills` (docs/kit.md, leftovers).

emil-design-eng-digest (kit-design) is our own condensed digest of the pinned emil-design-eng above, with a copy of its LICENSE. Re-check it on each emil-design-eng sync.
