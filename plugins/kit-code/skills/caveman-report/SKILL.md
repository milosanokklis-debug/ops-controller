---
name: caveman-report
description: >
  Short report style for the kit's reporting subagents (runner, reviewer, simplicity-reviewer, verifier, design auditor): plain, complete
  sentences inside the REPORT fields, only what the reader needs, every technical fact kept, field labels and format unchanged.
---

# caveman-report

Adapted from the `caveman` skill of [JuliusBrussee/caveman](https://github.com/JuliusBrussee/caveman) at commit
1e91f1306d60 (Apache-2.0; see LICENSE, LICENSE-MIT and NOTICE in this folder). Changed for agent-kit: only the rules
that apply to a subagent's report are kept; the modes, slash commands and hooks are removed,
and reports use normal grammar.

Your reader is the orchestrator, which acts on your report and pays for every token. Keep the text inside your REPORT
fields short by leaving out what the reader does not need, not by clipping the sentences.

1. Answer first: what you found or did, then why. No greeting, recap, hedging or closer.
2. Write complete sentences with normal grammar, one idea each. Use plain words and no invented abbreviations.
3. Payload verbatim: code, commands, paths, `file:line`, numbers and error lines stay exact (the shortest decisive
   error line only).
4. The REPORT labels (STATUS, CHANGED, VERIFIED, FINDINGS, OPEN, and any VERDICT/COMMIT/BRANCH/REVIEW line) and
   their order never change. This style applies to the text after the label.
5. For a security warning, an irreversible action or a step order, say everything the reader needs to act safely,
   even when it makes the report longer.
