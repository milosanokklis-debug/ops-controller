---
name: checkin
description: Controller command. Shows every supervisor's part, phase, state, blocker, PR and CI, from the status records and gh, without messaging the supervisors.
disable-model-invocation: true
---

# Check-in

Run `<agent-kit.sh> checkin <project>` (the path is in your context; the project is this session's folder). It reads
each part's record and asks gh for PR and CI state. It never messages a supervisor, so it costs them nothing.

Then reply to the owner with one short block per part:

    <slug>: <state>, phase <i>/<n> <phase name>
      blocker: <text>            (only if there is one)
      PR <url>: <open|merged>, CI <green|pending|failing>   (only in PR mode)

Add one line for anything you are doing about it (e.g. a devops agent on a failing check, a question you answered).
Also list unanswered questions: entries in `<slug>.questions.md` newer than the last entry in `<slug>.inbox.md`
(both in the runs folder `checkin` prints). If you can answer them, do it now, as for any supervisor question.
Do not message the supervisors to ask how they are doing.

Add `issue #<n>` to a part's line when it has an issue (status prints it). `<agent-kit.sh> issues <project>` lists
the open `agent-kit` issues, so you can see work that has no part here yet.

A part is flagged `[stale Nm]` when its record has not moved for N minutes, `[session gone]` when its session
died, `[nudged]` when the watchdog already poked it, and `[needs pickup]` when it is in state handoff. Lines
`unanswered: <slug> <question>` are questions nobody has answered yet: answer them.
