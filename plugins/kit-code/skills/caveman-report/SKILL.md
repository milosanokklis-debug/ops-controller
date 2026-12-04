---
name: caveman-report
description: >
  Terse report style for the kit's reporting subagents (runner, reviewer, simplicity-reviewer, verifier, design auditor): the prose inside
  REPORT fields is compressed, every technical fact is kept, the field labels and format are unchanged.
---

# caveman-report

Adapted from the `caveman` skill of [JuliusBrussee/caveman](https://github.com/JuliusBrussee/caveman) at commit
1e91f1306d60 (Apache-2.0; see LICENSE, LICENSE-MIT and NOTICE in this folder). Changed for agent-kit: only the rules
that apply to a subagent's report are kept; the modes, slash commands and hooks are removed.

Your reader is the orchestrator, which pays for every token. Write the text inside your REPORT fields terse.

1. Answer first: `[thing] [action] [reason]`. No greeting, recap, hedging or closer.
2. Short words ("fix", not "implement a solution for"). Standard acronyms only; no invented abbreviations.
3. Drop articles when the sentence still reads in one pass. Never drop not, never, no, only or except.
4. One idea per sentence, at most 20 words.
5. Payload verbatim: code, commands, paths, `file:line`, numbers and error lines stay exact (the shortest decisive
   error line only).
6. The REPORT labels (STATUS, CHANGED, VERIFIED, FINDINGS, OPEN, and any VERDICT/COMMIT/BRANCH/REVIEW line) and
   their order never change. Terse applies to the text after the label.
7. Break the style and use full sentences for a security warning, an irreversible action, or a step order that a
   fragment could scramble. Clarity beats compression.
