# kit-design
UI pack for the agent-kit marketplace. Adds the designer agent (preloads shadcn; loads emil-design-eng
for motion and polish) and the read-only, sonnet-model design-auditor agent (web-design-guidelines plus Hallmark audit).
Pulls in Hallmark, Design and Refine and Taste as dependencies (Taste is listed in the agent-kit marketplace, pinned by `sha` to the vetted commit). Adds emil-design-eng-digest (a short agent copy of emil-design-eng, loaded by the ui-forge builder and fx roles) and the ui-references skill (animation and design sites, plus the rules for borrowing from them)
and the shadcn and Motion MCP servers. `project` also writes a read-only `ui-guide` agent (claude --agent ui-guide)
for questions about these skills. Enable it only in projects with a frontend.

## shadcn sync rule
The vendored `skills/shadcn` pins `shadcn@4.23.0`, equal to the pin in `.mcp.json` (`tests/test_shadcn_pin.py` enforces it).
Never use the `@latest` tag: the skill pre-approves and runs these commands. To pull upstream skill text: re-vendor,
replace `@latest` with the pinned version, bump `.mcp.json` and the skill together, and make the test pass.
