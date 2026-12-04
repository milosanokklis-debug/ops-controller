---
name: talkdown
description: Controller command. `/kit-core:talkdown <part>` opens that live supervisor session for the owner and stops the controller auto-answering it; `/kit-core:talkdown done <part>` hands it back. With no argument it lists the parts.
disable-model-invocation: true
argument-hint: "[<part> | done <part>]"
---

# Talkdown: $ARGUMENTS

The agent-kit.sh path is in your context; the project is this session's folder.

- No argument: run `<agent-kit.sh> talkdown <project>` and show the owner the list (part, state, session). Ask which one.
- `done <part>`: run `<agent-kit.sh> talkdown <project> <part> done`. From now on you answer that supervisor's questions
  again. Read its `<part>.questions.md` for anything asked during the talkdown and answer what is still open.
- `<part>`: run `<agent-kit.sh> talkdown <project> <part>`. It writes the talkdown marker and prints `SESSION:` (the
  supervisor's app session id) and `TITLE:`.
  1. Open it for the owner: `mcp__ccd_window__open_session_in` with that session id and target `window` (load it with
     ToolSearch first). If the app refuses (it only pops out sessions it counts as yours, and only while this session is
     on screen), tell the owner: click "sup: <part>" in the sidebar.
  2. Tell the owner in one line: they are talking to the live supervisor with its full context; it knows; it can
     also shape the part's handoff with them before it executes. When they are done: `/kit-core:talkdown done <part>`.
  3. While the marker exists, do not answer that supervisor's questions and do not send it decisions. Questions from it
     wait. Everything else (other parts, devops, /checkin) goes on as normal.
