"""`opsctl job ...`: the hub calls a per-event agent may make, scoped to the job and role the listener gave it.

The listener sets OPSCTL_JOB_ID and OPSCTL_ROLE in the agent's env. Every command acts on that job only, and each
role gets only the calls its stage needs (ROLE_CMDS). This is a guard rail, not a sandbox: the agents run with
bypassPermissions. Exit 0 done, 1 hub error, 2 refused (nothing was sent), 3 blocked (imagegen: the job waits for
the owner).
"""
import argparse
import json
import math
import os
import re
import shlex
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

from opsctl import branch_repair, checksite, ci, credential, direction, followup, gate, handoff as handoff_check, infra, lane_mcp, newrepo, owner_path, prlimit, proof, qa, ref_delete, state
from opsctl.agents import BUILDERS, TIERS, data_block, is_plan
from opsctl.claude import MAX_RELATED
from opsctl.hub import MAX_TEXT, HubError
from opsctl.listen.common import ENDED, ESCALATED_HEAD
from opsctl.updater import _read_json

ROLE_CMDS = {
    "builder": {"show", "progress", "ask", "review", "done", "finish", "mode", "flag set devops", "attachments", "attach", "repo-create",
                "imagegen", "direction", "pr-ready", "qa-request", "touched", "owner-step", "owner-action branch-repair", "owner-action ref-delete",
                "owner-action credential", "proof run", "proof add", "proof list",
                "proof check", "pr-open", "pr-drop", "followup", "park"},
    "qualifier": {"show", "progress", "ask", "direction", "qualify", "attachments", "attach", "chat", "history", "board", "touched",
                  "new-repo ask", "new-repo create"},
    "steven": {"show", "progress", "helpmee", "answer", "board", "infra-approve-from-task", "infra-helpmee"},
    "devops": {"show", "progress", "restart", "flag set helpmee", "flag set devops", "flag clear stalled",
               "flag clear devops", "fix-pr", "fast-fix open", "fast-fix permanent", "fast-fix undo", "ci-push", "handback", "attachments", "attach", "kit-fault",
               "repo-create", "pr-drop", "browser", "owner-step", "owner-action branch-repair", "owner-action ref-delete", "owner-action credential", "park", "connection attach", "connection remove", "connection list"},
    "qa-kevin": {"show", "progress", "qa", "proof run", "proof list", "proof check", "followup"},
    "taskmaster": {"show", "check-result", "check-fix", "check-site", "owner-step"},
    "auditor": {"show", "progress", "finding", "spawn-fix", "target-note", "propose-project", "followup"},
}
# OPSCTL_SELFTEST_DIR: the only commands, none posts to a job
SELFTEST_CMDS = {"finding", "spawn-fix", "target-note", "followup"}
SELFTEST_REPO = "milosanokklis-debug/ops-controller"  # the self-test's fixtures live in this repo
METRICS = ("cost_usd", "num_turns", "duration_ms", "tokens", "failure_rate")  # hub v3.42 finding metric names
OUTCOMES = {"fixed": "fixed", "nothing": "nothing to do"}  # target-note --outcome -> the note's [tag]
BUCKETS = ("S", "M", "L", "XL")
_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_FINGERPRINT = re.compile(r"^[a-z0-9][a-z0-9._-]{0,199}$")
_TOKEN = re.compile(r"\bgh[pousr]_\w+|\bgithub_pat_\w+|\bsk-[\w-]+|\b(?i:bearer)\s+\S+")
_SECRET = re.compile(r"""(?i)((?:key|token|secret|password)\w{0,99}["']?\s*[=:]\s*["']?)[^\s"']+"""
                     r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(-----END [A-Z ]*PRIVATE KEY-----|$)")
_FIGMA_ID = re.compile(r"figma\.com/|node-id=", re.I)
ASK_AUDIENCE = {"builder": "steven", "qualifier": "owner"}
REASON_MAX = 1000
PROOF_HELP = ("a JSON list of 1 to 10 proof items (cmd: command, exit, excerpt; ref: path:line, excerpt; metric: "
              "name, before, after; link: url), at most 4000 characters")


Refused = proof.Refused


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refused(message)


def parser():
    p = _Parser(prog="opsctl job", description="hub calls for the agent's own job")
    job = _Parser(add_help=False)
    job.add_argument("--job", help="the job id (must be $OPSCTL_JOB_ID)")
    p.set_defaults(job=None)
    sub = p.add_subparsers(dest="action", parser_class=lambda **kw: _Parser(parents=[job], **kw))
    sub.add_parser("show", help="the job as JSON: state, handoff, questions, flags, progress")
    sub.add_parser("attachments", help="fetch this job's attachments into $OPSCTL_ATTACHMENTS and print their paths")
    at = sub.add_parser("attach", help="show the owner images (PNG, JPEG, WebP) on the job: in the chat for a PLAN "
                        "job's Qualifier, else as a progress entry")
    at.add_argument("images", nargs="+")
    at.add_argument("--caption", help="one line shown with the images")
    g = sub.add_parser("progress", help="add a progress entry")
    g.add_argument("--text", required=True)
    for k in ("issue-url", "pr-url", "branch", "session-ref"):
        g.add_argument("--" + k)
    g.add_argument("--step", type=int)
    g.add_argument("--of", type=int)
    sub.add_parser("ask", help="ask a question (builder: BigBossSteven; qualifier: the owner)").add_argument(
        "--text", required=True)
    r = sub.add_parser("new-repo", help="qualifier: a new private GitHub repo under the lane's own account, after the "
                       "owner approved its exact name").add_subparsers(dest="op", parser_class=_Parser, required=True)
    for op, text in (("ask", "ask the owner to approve the name, then end your turn"),
                     ("create", "create the repo the owner approved, with a first commit on main")):
        o = r.add_parser(op, help=text)
        o.add_argument("--name", required=True, help="name or owner/name (the owner is github.default)")
        if op == "ask":
            o.add_argument("--why", required=True, help="one line for the owner: what the repo is for")
    c = sub.add_parser("chat", help="qualifier, PLAN job: print the owner's unread chat messages (instructions) and "
                       "mark them read; --all: the whole chat history, nothing marked read")
    c.add_argument("--all", "--history", dest="all", action="store_true")
    h = sub.add_parser("history", help="qualifier: the lane's done jobs (one line each) and the quartiles of their "
                       "minutes, to size this job against")
    h.add_argument("--repo", help="owner/name: only this repo's jobs")
    t = sub.add_parser("touched", help="qualifier, builder: recent commits on these paths in this clone, one line "
                       "each with its PR and job: earlier fixes not to undo")
    t.add_argument("paths", nargs="+")
    t.add_argument("--days", type=int, default=30, help="how far back (default 30)")
    t.add_argument("--since", help="only commits after this ref (e.g. the merge-base), instead of --days")
    sub.add_parser("helpmee", help="steven: ask the owner (HELPMEE)").add_argument("--text", required=True)
    i = sub.add_parser("imagegen", help="builder: does the image generator work? Signed in: exit 0. Signed out or "
                       "failing: one HELPMEE to the owner, exit 3; the job waits until Figma works and the "
                       "owner answers `done`")
    i.add_argument("--failed", help="Figma failed with this error (no URLs, keys or ids): blocked, one HELPMEE")
    d = sub.add_parser("direction", help="qualifier, ui-* builder: ask the owner to pick an art direction from "
                       "one image per option (or send feedback for a new round); end your turn after it")
    d.add_argument("--round", required=True, type=int)
    d.add_argument("--text", help="the question, one line")
    d.add_argument("--option", action="append", nargs=3, default=[], metavar=("LETTER", "IMAGE", "NOTE"),
                   help="2 to 5 times, letters A, B, C... in order; IMAGE is a PNG, JPEG or WebP file")
    d.add_argument("--failed", metavar="REASON", help="the images could not be made: one HELPMEE to the owner, exit 3")
    a = sub.add_parser("answer", help="steven: answer a steven question of this job, or an owner question the "
                       "Qualifier asked (job needs_answers)")
    a.add_argument("--question", required=True)
    a.add_argument("--text", required=True)
    a.add_argument("--proof-file", help="required when the text claims (works, fixed, passes...): " + PROOF_HELP)
    sub.add_parser("infra-approve-from-task", help="steven: approve QA Kevin's infra overrun with the owner's words "
                   "from the task (verbatim in the prompt or handoff); never for Grafana over the free plan"
                   ).add_argument("--quote", required=True)
    sub.add_parser("infra-helpmee", help="steven: no cheaper way; ask the owner with the infra table").add_argument(
        "--reason", required=True)
    sub.add_parser("board", help="steven, qualifier: the lane's jobs, one line each (read-only); --job <id> shows one "
                   "in detail, with its handoff's Files: lines")
    q = sub.add_parser("qualify", help="qualifier: store the handoff and brief")
    q.add_argument("--handoff-file", required=True)
    q.add_argument("--brief", required=True)
    q.add_argument("--tier", required=True, choices=["opus", "sonnet"], help="the Builder's model (required)")
    q.add_argument("--mode", required=True, choices=["light", "critical"],
                   help="how the job is built: light (one agent) or critical (reviewers and a verifier gate the merge)")
    q.add_argument("--reasoning", required=True)
    q.add_argument("--agent", required=True, choices=list(BUILDERS),
                   help="the Builder definition that runs the job (required; say why in --reasoning)")
    estimate_args(q)
    infra_args(q)
    q.add_argument("--handoff-unchanged", action="store_true",
                   help="store the handoff even though it equals the stored one (the owner's change needs no handoff edit)")
    q.add_argument("--repo", help="owner/name of the main repo, for a job created without one")
    q.add_argument("--related-repo", action="append", default=[], dest="related",
                   help="owner/name of another repo the job changes (repeat, at most %d)" % MAX_RELATED)
    r = sub.add_parser("review", help="builder: the PR is open (one --pr per repo changed); with --review, --verdict "
                       "and --sha (one per --pr, the PR's head) it records the critical gate")
    r.add_argument("--pr", action="append")
    r.add_argument("--review", choices=gate.VALUES, help="the reviewers' result")
    r.add_argument("--verdict", choices=gate.VALUES, help="the independent verifier's result")
    r.add_argument("--sha", action="append", help="the PR head both checked (one per --pr, same order)")
    r.add_argument("--proof-file", help=PROOF_HELP + " (required with --review: the checks the reviewers and the "
                   "verifier ran)")
    r = sub.add_parser("pr-ready", help="builder: the checks pass locally and the branch is pushed; mark the job's PR ready "
                       "so that CI starts. In a repo whose CI runs on drafts it stays a draft")
    r.add_argument("--pr", required=True, action="append")
    r = sub.add_parser("qa-request", help="builder, QA Kevin required: CI is green (and the critical gate recorded) at "
                       "each PR's head; QA Kevin reviews it next. End your turn after it")
    r.add_argument("--pr", required=True, action="append")
    r.add_argument("--sha", required=True, action="append", help="the PR's head (one per --pr, same order)")
    r.add_argument("--results-file", required=True, help="the local test command(s) you ran and their output")
    r = sub.add_parser("qa", help="qa-kevin: record your verdict on a PR at its head; it goes to the job and the PR, "
                       "and the listener resumes the Builder with it")
    r.add_argument("--verdict", required=True, choices=gate.VALUES)
    r.add_argument("--pr", required=True)
    r.add_argument("--sha", required=True, help="the PR head you reviewed")
    r.add_argument("--findings-file", required=True, help="your findings: file:line, what is wrong, the fix")
    r.add_argument("--proof-file", required=True, help=PROOF_HELP + " (a PASS: a cmd with exit 0; a FAIL: a ref or "
                   "a failing cmd)")
    infra_args(r)
    r.add_argument("--infra-agree", choices=["yes", "no"],
                   help="work lane with an infra estimate: are your final numbers within it and its caps? "
                   "no records FAIL (infra) and asks BigBossSteven")
    sub.add_parser("done", help="builder: every PR is merged or dropped; the job is done").add_argument(
        "--pr", required=True, action="append", help="a PR of the job; its other recorded PRs are checked too")
    a = sub.add_parser("pr-open", help="builder of an AI-managed project: open the job's one PR on this repo, from the job's "
                       "pushed branch; refused when the repo already has one for this job")
    a.add_argument("--repo", required=True, help="owner/name, one of the job's repos")
    a.add_argument("--title", required=True)
    a.add_argument("--body-file", required=True)
    a.add_argument("--draft", action="store_true")
    a = sub.add_parser("pr-drop", help="builder, devops: a PR of a multi-PR job was closed without a merge on purpose; it "
                       "no longer holds the job's done")
    a.add_argument("--pr", required=True)
    a.add_argument("--reason", required=True, help="why its change is not needed, or which PR has it")
    a = sub.add_parser("finish", help="local-builder: post the report and end the job done (no PR)")
    a.add_argument("--report-file", required=True)
    a.add_argument("--not-achieved", action="store_true", help="the steps could not run: the first call asks BigBossSteven, "
                   "the next one, once he approved, ends the job failed as not achieved (hub v3.102)")
    a.add_argument("--reason", help="with --not-achieved: why, at most %d characters" % REASON_MAX)
    pf = sub.add_parser("proof", help="builder: record and read the job's proofs (hub v3.78); qa-kevin: re-run a "
                        "sample with --step qa --kind rerun")
    ops = pf.add_subparsers(dest="op", parser_class=_Parser)
    ops.required = True
    for name, what in (("run", "run a command you already run (once), print its output, record its exit code, "
                        "output tail and HEAD; exits with the command's code"),
                       ("add", "record a proof you did not run here: a CI link, a screenshot, a file, a review")):
        o = ops.add_parser(name, help=what)
        o.add_argument("--step", required=True, help="1..n, done:1..done:k, simplicity or qa")
        o.add_argument("--kind", required=True, help=", ".join(proof.KINDS))
        o.add_argument("--repo", help="owner/name (default: the cwd's origin)")
        if name == "run":
            o.add_argument("cmd", nargs="*", help="-- the command and its arguments")
        else:
            o.add_argument("--sha", help="the commit it proves (default: the cwd's HEAD)")
            o.add_argument("--command")
            o.add_argument("--exit-code", type=int)
            o.add_argument("--excerpt-file", help="its output; the last 2000 characters are kept")
            o.add_argument("--link", help="an http(s) URL or an absolute path")
    ops.add_parser("list", help="the job's proofs, one JSON line each (data)")
    ops.add_parser("check", help="what the proof gate still misses at the current PR heads; exit 1 when anything")
    m = sub.add_parser("mode", help="builder: raise the job's build mode to critical (never lowered)")
    m.add_argument("mode", choices=["critical"])
    m.add_argument("--reason", required=True)
    f = sub.add_parser("flag", help="set or clear a flag on this job")
    f.add_argument("op", choices=["set", "clear"])
    f.add_argument("--kind", required=True, choices=["stalled", "question", "helpmee", "devops"])
    f.add_argument("--reason")
    sub.add_parser("restart", help="devops: ask the listener to restart the Builder").add_argument("--note", default="")
    x = sub.add_parser("park", help="builder, devops: hold this job's Builder until another job has ended; the listener "
                                    "resumes it then")
    x.add_argument("--until-job", required=True, help="id of the job to wait for, in this lane and not ended")
    x.add_argument("--reason", required=True, help="why, at most %d characters" % REASON_MAX)
    x = sub.add_parser("fix-pr", help="devops: push a repo fix from its devops/<topic> branch as a PR with auto-merge")
    x.add_argument("--dir", required=True, help="the checkout, on branch devops/<topic> with the fix committed")
    x.add_argument("--title", required=True)
    x.add_argument("--body", default="")
    x.add_argument("--proof-file", help="required: the proof the fix works; " + PROOF_HELP)
    x = sub.add_parser("fast-fix", help="devops, in an AI-managed project: a small fix that is merged when CI is green")
    x = x.add_subparsers(dest="op", parser_class=_Parser)
    x.required = True
    o = x.add_parser("open", help="push devops/<topic> as a ready PR and record it on the hub; run it again after a repair "
                     "commit. At most 5 files and 50 changed lines, no migration, secret, sign-in or CI file: else "
                     "nothing is pushed, a normal job is created and the exit code is 2")
    o.add_argument("--dir", required=True, help="the checkout, on branch devops/<topic> with the fix committed")
    o.add_argument("--title", required=True)
    o.add_argument("--reason", required=True, help="what it unblocks, at most %d characters" % REASON_MAX)
    o = x.add_parser("permanent", help="open the second PR, which makes a merged fast fix permanent: any size, the same "
                     "forbidden files")
    o.add_argument("--id", required=True, help="the fast fix, as `open` printed it")
    o.add_argument("--dir", required=True, help="the checkout, on a new branch devops/<topic> with the work committed")
    o.add_argument("--title", required=True)
    o = x.add_parser("undo", help="open a PR that reverts a merged fast fix; possible until its permanent PR is merged")
    o.add_argument("--id", required=True, help="the fast fix, as `open` printed it")
    o.add_argument("--reason", required=True, help="why it must go, at most %d characters" % REASON_MAX)
    r = sub.add_parser("repo-create", help="devops, builder: create a new empty GitHub repo under the lane's account "
                       "(private unless --public); refuses an existing one")
    r.add_argument("--name", required=True)
    r.add_argument("--description", default="")
    r.add_argument("--readme", action="store_true", help="GitHub makes the first commit with a README")
    r.add_argument("--public", action="store_true")
    r.add_argument("--clone", action="store_true", help="also clone it under the work root")
    c = sub.add_parser("ci-push", help="devops: push a CI fix onto the job's own PR branch (plain push, checks first)")
    c.add_argument("--dir", required=True, help="the job's checkout, on the job's branch with the fix committed")
    c.add_argument("--proof-file", help="required: the proof the fix works; " + PROOF_HELP)
    sub.add_parser("handback", help="devops: the red CI is the job's own code; the Builder fixes it on its branch"
                   ).add_argument("--note", required=True, help="the failing check output")
    k = sub.add_parser("kit-fault", help="devops: the fault was in the kit itself; file it as one hub-lane job (or a "
                       "sighting on the open one of the same fingerprint)")
    k.add_argument("--repo", required=True, help="owner/name of the hub repo the fix belongs in")
    k.add_argument("--fingerprint", required=True, help="<component>-<symptom> slug, the same for the same fault")
    k.add_argument("--title", required=True)
    k.add_argument("--evidence-file", required=True, help="error text, where it was seen, the local workaround")
    k.add_argument("--fix", required=True, help="the permanent fix wanted")
    k.add_argument("--related-repo", action="append", default=[], dest="related")
    c = sub.add_parser("check-result", help="taskmaster: record the one result of this job's check")
    c.add_argument("--outcome", required=True, choices=("confirmed", "problems", "waits_owner", "cannot_verify"))
    c.add_argument("--items-file", required=True, help="a JSON list of at most 30 tested items: title, kind (e2e or "
                   "check), status (pass, fail or skip), where (live or copy), proof: " + PROOF_HELP)
    c.add_argument("--cleaned-up", required=True, choices=("yes", "no"), help="all test data is removed")
    c.add_argument("--reason", help="why; required for cannot_verify")
    c = sub.add_parser("check-fix", help="taskmaster: send one problem on as a fix job, or link the open job that covers it")
    c.add_argument("--fingerprint", required=True, help="a slug, the same for the same problem")
    c.add_argument("--title", required=True)
    c.add_argument("--evidence-file", required=True, help="what you did, what you saw, what you expected")
    c.add_argument("--fix-file", required=True, help="what done means")
    c.add_argument("--repo", required=True, help="owner/name of the repo the fix belongs in")
    c.add_argument("--related-repo", action="append", default=[], dest="related")
    c.add_argument("--existing-job", help="the open job that already covers it")
    c = sub.add_parser("check-site", help="taskmaster: a throwaway copy of the live website to test on")
    c.add_argument("op", choices=("start", "stop"))
    o = sub.add_parser("owner-step", help="record a step only the owner can do as a to-do of this job; a repeat adds none")
    o.add_argument("--title", required=True, help="what the owner has to do, in a few words")
    o.add_argument("--steps-file", required=True, help="plain numbered steps with links; never a secret")
    o.add_argument("--blocks", required=True, help="what does not work until it is done")
    w = sub.add_parser("owner-action", help="builder, devops: ask for a step the owner finishes on the site; the job "
                                            "goes on by itself, so end your turn after it")
    w = w.add_subparsers(dest="op", parser_class=_Parser)
    w.required = True
    r = w.add_parser("branch-repair", help="move this job's own branch in one repo back to a commit (one button)")
    r.add_argument("--repo", required=True, help="owner/name, a repo of this job")
    r.add_argument("--to", required=True, help="the commit to go back to; the later commits leave the branch")
    r.add_argument("--why", required=True, help="why, for the owner")
    r = w.add_parser("ref-delete", help="delete one branch or deleted/ tag whose commit must not stay public (one button); "
                                        "the device keeps a private backup")
    r.add_argument("--repo", required=True, help="owner/name, a repo of this job")
    r.add_argument("--ref", required=True, help="refs/heads/<branch> or refs/tags/deleted/...; never the default branch")
    r.add_argument("--commit", required=True, help="the full sha of the commit the ref leads to")
    r.add_argument("--reason", required=True, dest="why", metavar="REASON", help="why, for the owner; do not repeat the private text")
    r = w.add_parser("credential", help="give this device a missing credential (one form); you never see the value")
    r.add_argument("--name", required=True, help="the connection: planner-access, or a server of this lane that takes a key")
    r.add_argument("--why", required=True, help="why, for the owner")
    n = sub.add_parser("connection", help="devops: the MCP servers attached to this lane, for its Builders only")
    n = n.add_subparsers(dest="op", parser_class=_Parser)
    n.required = True
    lane_mcp.add_ops(n)
    n.add_parser("list", help="this lane's servers with their state")
    b = sub.add_parser("browser", help="devops: drive the owner's signed-in Chrome profile of this lane, on the sites "
                       "he allowed, for a web step with no CLI or API; exit 3: the owner was asked, end your turn")
    ops = b.add_subparsers(dest="op", parser_class=_Parser)
    ops.required = True
    ops.add_parser("open", help="start the session (one at a time; it ends after 10 idle minutes, 30 in all)")
    ops.add_parser("goto", help="open an https page of an allowed site").add_argument("--url", required=True)
    ops.add_parser("snapshot", help="the page's text and its controls with their refs (data)")
    ops.add_parser("click", help="click a control").add_argument("--ref", required=True, type=int)
    o = ops.add_parser("type", help="fill a text field, or pick a select's option; never a password or a code")
    o.add_argument("--ref", required=True, type=int)
    o.add_argument("--text", required=True)
    ops.add_parser("screenshot", help="save a masked screenshot and print its path")
    ops.add_parser("save-token", help="move the new token on the page into the lane's secrets file"
                   ).add_argument("--name", required=True, help="its variable name, e.g. GH_DEPLOY_TOKEN")
    ops.add_parser("close", help="end the session")
    a = sub.add_parser("finding", help="auditor: file a finding on the current target (the job's auditor, "
                       "$OPSCTL_AUDIT_TARGET); a duplicate of open or merged work prints `duplicate: skipped`")
    a.add_argument("--kind", required=True)
    a.add_argument("--fingerprint", required=True, help="stable id of the problem, the same on every run")
    a.add_argument("--summary", required=True)
    a.add_argument("--metric", choices=METRICS, help="what the fix should lower")
    a.add_argument("--metric-agent")
    a.add_argument("--metric-repo")
    a.add_argument("--baseline", type=float, help="the metric's value now, from the stats (needs a metric item in "
                   "the proof)")
    a.add_argument("--proof-file", help="required: " + PROOF_HELP)
    a = sub.add_parser("followup", help="builder, qa-kevin, auditor: file a finding nobody fixes now as a GitHub issue "
                       "(once per fingerprint) and print its line for the PR's follow-up list")
    a.add_argument("--kind", required=True, choices=followup.KINDS)
    a.add_argument("--fingerprint", required=True, help="stable id of the problem, the same on every run")
    a.add_argument("--title", required=True)
    a.add_argument("--at", required=True, help="path:line in the repo")
    a.add_argument("--problem", required=True, help="what goes wrong and when")
    a.add_argument("--fix", required=True, help="the suggested fix")
    a.add_argument("--proof-file", required=True, help=PROOF_HELP)
    a.add_argument("--repo", help="owner/name: another repo of the job, or on the hub lane a hub repo (default: the "
                   "job's repo)")
    a.add_argument("--pr", help="the PR the finding came from")
    a = sub.add_parser("spawn-fix", help="auditor: start an approved fix job for a finding with your handoff, or "
                       "with --owner-approval send the handoff for the owner to approve first; does not wait for it")
    a.add_argument("--finding", required=True)
    a.add_argument("--handoff-file", required=True)
    a.add_argument("--title", required=True)
    a.add_argument("--agent", required=True, choices=list(BUILDERS))
    a.add_argument("--tier", required=True, choices=list(TIERS))
    a.add_argument("--mode", required=True, choices=["light", "critical"])
    a.add_argument("--brief")
    a.add_argument("--repo", help="owner/name (default: this job's repo)")
    a.add_argument("--related-repo", action="append", default=[], dest="related")
    a.add_argument("--owner-approval", action="store_true",
                   help="the job waits for the owner's approval (PLAN drive); required for the agent-improver")
    a = sub.add_parser("propose-project", help="hub-improver: send the findings document as one hub project for "
                       "the owner to approve (once per job); does not wait for it")
    a.add_argument("--title", required=True)
    a.add_argument("--proposal-file", required=True)
    a = sub.add_parser("target-note", help="auditor: end the current target with its outcome")
    a.add_argument("--outcome", required=True, choices=list(OUTCOMES))
    t = a.add_mutually_exclusive_group(required=True)
    t.add_argument("--text")
    t.add_argument("--text-file", help="read the note from this file (up to 10,000 characters)")
    return p


def _devops_runs(jid, env):
    if not state.aux_running(env["OPSCTL_STATE_DIR"], jid, "devops"):
        raise Refused("no Devops run of job %s is in the listener's state" % jid)


def _browser(hub, jid, role, args, env, out):
    from opsctl import browser_session
    _devops_runs(jid, env)
    return browser_session.command(args, env, out)


def _connection(hub, jid, role, args, env, out):
    _devops_runs(jid, env)
    return lane_mcp.command(args, env, out)


def _find(hub, jid):
    j = hub.job(jid)
    return j if isinstance(j, dict) else None


def _gh(argv):
    try:
        p = subprocess.run(["gh"] + list(argv), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)
    return p.returncode, p.stdout if p.returncode == 0 else p.stdout + p.stderr


def main(argv, env=None, hub=None, out=None, gh=None):
    """gh: argv -> (rc, stdout), for the PR checks (default: the gh CLI)."""
    env = os.environ if env is None else env
    out = out or sys.stdout
    try:
        return _run(argv, env, hub, out, ci.Reads(gh or _gh))
    except Refused as e:
        out.write("opsctl job: refused: %s\n" % e)
        return 2
    except HubError as e:
        out.write("opsctl job: hub said: %s\n" % e)
        return 1


def _run(argv, env, hub, out, gh):
    jid, role = env.get("OPSCTL_JOB_ID"), env.get("OPSCTL_ROLE")
    if not jid or role not in ROLE_CMDS:
        raise Refused("only for agents the listener started (OPSCTL_JOB_ID and OPSCTL_ROLE unset)")
    if not _ID.match(jid):
        raise Refused("bad job id in OPSCTL_JOB_ID")
    args = parser().parse_args(list(argv))
    if not args.action:
        raise Refused("no command")
    if args.action == "board":  # read-only: --job names another job of the lane
        if args.job is not None and not _ID.match(args.job):
            raise Refused("bad job id in --job")
    elif args.job is not None and args.job != jid:
        raise Refused("this session works on job %s only" % jid)
    key = args.action + {"flag": " %s %s" % (getattr(args, "op", ""), getattr(args, "kind", "")),
                         "proof": " %s" % getattr(args, "op", ""),
                         "connection": " %s" % getattr(args, "op", ""),
                         "owner-action": " %s" % getattr(args, "op", ""),
                         "fast-fix": " %s" % getattr(args, "op", ""),
                         "new-repo": " %s" % getattr(args, "op", "")}.get(args.action, "")
    if key not in ROLE_CMDS[role]:
        raise Refused("%s may not run `%s`" % (role, key))
    if env.get("OPSCTL_SELFTEST_DIR") and key not in SELFTEST_CMDS:
        raise Refused("a self-test session has no hub job: only %s" % ", ".join(sorted(SELFTEST_CMDS)))
    if args.action == "flag" and args.op == "set" and not args.reason:
        raise Refused("flag set needs --reason")
    if hub is None:
        from opsctl import config
        from opsctl.hub import CliHub
        hub = CliHub(cli=config.hub_cli(), env=dict(env))
    args.gh = gh
    if role == "steven" and args.action in ("helpmee", "progress") and (_find(hub, jid) or {}).get("state") == "needs_answers":
        raise Refused("job %s waits for the owner's answers to the Qualifier: no %s here. To leave a question for "
                      "the owner, leave it open for the owner and end your turn" % (jid, args.action))
    return ACTIONS[args.action](hub, jid, role, args, env, out)


def _show(hub, jid, role, args, env, out):
    j = _find(hub, jid)
    if j is None:
        out.write("opsctl job: job %s not found in this device's lane\n" % jid)
        return 1
    out.write(json.dumps(j, indent=1, sort_keys=True) + "\n")
    return 0


def _attachments(hub, jid, role, args, env, out):
    from opsctl import attachments
    return attachments.command(env, out)


def _attach(hub, jid, role, args, env, out):
    from opsctl import attachments
    _free_text(attachments.clean_caption(args.caption))

    def post(text):
        if role == "qualifier" and is_plan(_find(hub, jid)):
            hub.append_job_chat(jid, [{"kind": "text", "body": {"text": text}}])
        else:
            hub.progress(jid, text)
    return attachments.attach(args.images, args.caption, *_job_images(jid, env), post, env, out)


def _job_images(jid, env):
    """The website's (route, query) for this job's images."""
    from opsctl import attachments
    return "/api/ops/job-attachments", {"lane": attachments.load_conf(env).get("lane") or "", "job": jid}


def _free_text(text):
    if gate.reserved(text):
        raise Refused("progress text may not start with `gate:` or `qa:`; record the gate with `opsctl job review "
                      "--review --verdict --sha` and ask QA Kevin with `opsctl job qa-request`")
    if text.lstrip().lower().startswith("pr dropped:"):
        raise Refused("progress text may not start with `PR dropped:`; drop a closed PR with `opsctl job pr-drop`")


def _progress(hub, jid, role, args, env, out):
    _free_text(args.text)
    for kind, v in (("pr_url", args.pr_url), ("branch", args.branch), ("session_ref", args.session_ref)):
        _valid(kind, v)
    hub.progress(jid, args.text, issue_url=args.issue_url, pr_url=args.pr_url, branch=args.branch,
                 session_ref=args.session_ref, step=args.step, of=args.of)
    out.write("progress posted\n")
    return 0


UNREAD = ("opsctl job: an owner chat message is unread (PLAN job): run `opsctl job chat`, take it into account, "
          "then go on\n")


def _unread(hub, jid):
    j = _find(hub, jid) or {}
    return j.get("drive") == "plan" and bool((j.get("chat") or {}).get("unread_owner"))


def _no_new_repo(text):
    if newrepo.reserved(text):
        raise Refused("a NEW REPO question comes only from `opsctl job new-repo ask`")


def _ask(hub, jid, role, args, env, out):
    _no_new_repo(args.text)
    if args.text.lstrip().upper().startswith("ART DIRECTION"):
        raise Refused("an art-direction question needs an image per option: ask it with `opsctl job direction`")
    if args.text.lstrip().startswith(NOT_ACHIEVED):
        raise Refused("a NOT ACHIEVED question comes only from `opsctl job finish --not-achieved`")
    return _post_question(hub, jid, role, args.text, out, env)


def _handed(hub, jid, kind, text, env, out, args=None, waits=True):
    """The board's PM got what would go to the owner, and the agent was told; False without a PM."""
    if not owner_path.hand_over(hub, _find(hub, jid), kind, text, env, args, waits):
        return False
    out.write(owner_path.END_TURN)
    return True


def _post_question(hub, jid, role, text, out, env, audience=None, kind="question"):
    """kind: what the PM reads in the mark of a question for the owner."""
    if (audience or ASK_AUDIENCE[role]) == "owner" and _handed(hub, jid, kind, text, env, out):
        return 0
    try:
        ok = hub.ask(jid, text, audience=audience or ASK_AUDIENCE[role]) is not False
    except HubError as e:
        if e.status == 409 and role == "qualifier" and _unread(hub, jid):
            ok = False
        else:
            raise
    if not ok:
        out.write(UNREAD if role == "qualifier" and _unread(hub, jid) else "opsctl job: the hub refused the question\n")
        return 1
    out.write("asked; end your turn now, you are resumed with the answer\n")
    return 0


def _new_repo(hub, jid, role, args, env, out):
    from opsctl import accounts, settings
    try:
        conf = settings.load(env)
    except settings.SettingsError as e:
        raise Refused(str(e))
    job = _find(hub, jid) or {}
    if "hub" in (conf["lane"], job.get("lane")):
        raise Refused("no new repos on the hub lane: the owner makes one by hand and adds it to hub_repos")
    gh = accounts.GitHub(conf["github"], env)
    full = newrepo.full_name(args.name, gh.default_login)
    if args.op == "ask" and newrepo.is_open(job, full):
        out.write("the question for %s is already open; end your turn now, you are resumed with the answer\n" % full)
        return 0
    if job.get("state") != "qualifying":
        raise Refused("job %s is %s; a new repo is made only while the job is qualifying" % (jid, job.get("state")))
    if args.op == "ask":
        why = " ".join(args.why.split())
        if not why:
            raise Refused("--why is empty: say in one line what the repo is for")
        if len(why) > 500:
            raise Refused("--why has %d characters, at most 500: say in one line what the repo is for" % len(why))
        newrepo.check_free(gh, full)
        return _post_question(hub, jid, role, newrepo.question(full, why), out, env, kind="new-repo")
    q = newrepo.approval(job, full, env)
    try:
        repo = newrepo.create(gh, full, jid, before_post=lambda: hub.progress(
            jid, "new repo: creating the private GitHub repo %s (question %s, approved by %s)"
            % (full, q["id"], q["answered_by"])))
    except accounts.AccountError as e:
        out.write("opsctl job: %s\n" % e)
        return 1
    created = "new repo: created %s (main at " % repo["url"]
    if not any(str(p.get("text")).startswith(created) for p in job.get("progress") or []):
        hub.progress(jid, created + "%s)" % repo["sha"])
    out.write("created %s, main at %s; go on with --repo %s\n" % (repo["url"], repo["sha"], full))
    return 0


def _chat(hub, jid, role, args, env, out):
    """A PLAN job's unread owner messages, then marked read (--all: the whole history, nothing marked). They are the owner's instructions, whoever posted them
    (the website posts as service:...)."""
    from opsctl.listen.qualifier_chat import all_chat, owner_section, unread_owner
    if args.all:
        texts = [m for m in all_chat(hub, jid) if m.get("kind") == "text"]
        for m in texts:
            out.write("[seq %s] %s:\n%s\n\n" % (m.get("seq"), "owner" if m.get("role") == "owner" else "you",
                                                 (m.get("body") or {}).get("text") or ""))
        if not texts:
            out.write("no chat messages\n")
        return 0
    msgs = unread_owner(hub, _find(hub, jid) or {})
    if not msgs:
        out.write("no unread owner chat messages\n")
        return 0
    out.write(owner_section(msgs) + "\n")
    hub.read_job_chat(jid, max(int(m.get("seq") or 0) for m in msgs))
    return 0


MERGE_CI = re.compile(r"--admin|merge (is )?blocked|blocked .*merge|branch protection|required check|\bno CI\b"
                      r"|checks? (are )?(pending|failing|red)", re.I)


def _helpmee(hub, jid, role, args, env, out):
    _no_new_repo(args.text)
    if MERGE_CI.search(args.text):
        raise Refused("a blocked merge or CI is not an owner matter: read `gh pr view <url> --json "
                      "statusCheckRollup,mergeStateStatus`; pending: answer wait for checks; red: devops; CLEAN: "
                      "merge normally without --admin. A real secret or login need: ask for it without the merge words")
    if _handed(hub, jid, "helpmee", args.text, env, out):
        return 0
    if hub.ask(jid, args.text, audience="owner") is False:
        out.write("opsctl job: the hub refused the HELPMEE\n")
        return 1
    out.write("HELPMEE raised\n")
    return 0


def _infra_job(hub, jid, env):
    """(job, other jobs' Grafana use, caps) of a work-lane job with QA Kevin's infra review."""
    from opsctl import settings
    j = _find(hub, jid) or {}
    if j.get("lane") != "work" or not j.get("infra_estimate") or not j.get("infra_review"):
        raise Refused("job %s has no QA Kevin infra review to act on" % jid)
    usage = hub.grafana_usage(exclude=jid) or {}
    return j, {k: usage.get(k, 0) for k in infra.GRAFANA}, infra.caps(settings.load(env))


def _infra_approve_from_task(hub, jid, role, args, env, out):
    j, others, c = _infra_job(hub, jid, env)
    quote = args.quote.strip()
    if len(quote) < 10 or not any(quote in (j.get(k) or "") for k in ("prompt", "handoff")):
        raise Refused("the quote must be at least 10 characters, word for word from the job's prompt or handoff")
    rev = j["infra_review"]
    rest = infra.not_covered(infra.compare(j["infra_estimate"], rev["final"], rev.get("basis")), {"source": "task"})
    if rest:
        raise Refused("the task approves cost only; also over or unexplained: %s. Ask for a cheaper fix, or "
                      "`opsctl job infra-helpmee`" % ", ".join(sorted(rest)))
    if infra.grafana_over(rev["final"], others, c):
        raise Refused("Grafana over the free plan with every live work-lane job combined: nothing approves that; "
                      "ask for a cheaper fix, or `opsctl job infra-helpmee`")
    body = {k: rev[k] for k in ("reviewer", "sha", "pr", "final", "basis", "agree", "verdict") if k in rev}
    hub.put_infra_review(jid, dict(body, grafana_others=others, approval={"source": "task", "quote": quote}))
    out.write("infra overrun approved from the task; answer the question so the Builder asks QA Kevin again\n")
    return 0


def _infra_helpmee(hub, jid, role, args, env, out):
    j, others, c = _infra_job(hub, jid, env)
    text = infra.helpmee_text(j, others, c, " ".join(args.reason.split()))
    if _handed(hub, jid, "infra", text, env, out):
        return 0
    if hub.ask(jid, text, audience="owner") is False:
        out.write("opsctl job: the hub refused the HELPMEE\n")
        return 1
    out.write("HELPMEE raised\n")
    return 0


def _imagegen(hub, jid, role, args, env, out):
    from opsctl import imagegen
    user = env.get("USER")
    if args.failed is not None:
        if not args.failed.strip():
            raise Refused("--failed needs the error")
        _no_figma_ids(args.failed)
        prefix, text = imagegen.FAILING_PREFIX, imagegen.failing(user, args.failed[:1000])
    else:
        rcs = []

        def probe():
            rc, listing = imagegen.mcp_list(env=dict(env))
            rcs.append(rc)
            return rc, listing
        st = imagegen.state(probe)
        if st == "unknown":
            st = imagegen.state(probe)
        if st == "signed-in":
            out.write("signed-in: generate with Figma generate_image\n")
            return 0
        if st == "unknown":
            prefix, text = imagegen.FAILING_PREFIX, imagegen.failing(user, "`claude mcp list` failed (rc %s)" % rcs[-1])
        else:
            prefix, text = imagegen.HELPMEE_PREFIX, imagegen.helpmee(user)
    j = _find(hub, jid) or {}
    asked = direction.open_question(j.get("questions"), prefix)
    if owner_path.hand_over(hub, j, "imagegen", asked or text, env):
        out.write("blocked: %s" % owner_path.END_TURN)
        return 3
    if not asked and hub.ask(jid, text, audience="owner") is False:
        out.write("opsctl job: the hub refused the HELPMEE\n")
        return 1
    out.write("blocked: %s; post progress and end your turn; you are resumed when the owner answers\n"
              % ("this HELPMEE is open already" if asked else text))
    return 3


def _no_figma_ids(text):
    if _FIGMA_ID.search(text):
        raise Refused("the text names a Figma URL or node id; leave Figma URLs, file keys and node ids out")


def _direction(hub, jid, role, args, env, out):
    from opsctl import attachments
    if args.round < 1:
        raise Refused("--round must be 1 or more")
    for text in [args.text or "", args.failed or ""] + [note for _, _, note in args.option]:
        _no_figma_ids(text)
    j = _find(hub, jid) or {}
    if role == "builder" and not str(j.get("agent") or "").startswith("ui-"):
        raise Refused("only a Qualifier or a ui-* job asks the owner for an art direction")
    if args.failed is not None:
        if not args.failed.strip() or args.option:
            raise Refused("--failed needs the reason, and no --option")
        return _direction_failed(hub, jid, role, j, args.failed, out, env)
    text = direction.one_line("--text", args.text, direction.MAX_QUESTION)
    options = direction.read_options(args.option, env)
    if direction.open_question(j.get("questions"), direction.prefix(args.round)):
        out.write("round %d's question is open already; post progress and end your turn\n" % args.round)
        return 0
    try:
        ids, confirm = attachments.upload_images(options, *_job_images(jid, env), env)
    except attachments.AttachError as e:
        return _direction_failed(hub, jid, role, j, str(e), out, env)
    asked = direction.question(args.round, text, [note for _, _, note in options], ids)
    rc = _post_question(hub, jid, role, asked, out, env, audience="owner", kind="direction")
    err = confirm() if rc == 0 else None
    if err is not None:
        out.write("the question's images are not confirmed: %s. The website drops them after a day; do not ask again "
                  "now, say so in progress.\n" % err)
        return 1
    return rc


def _direction_failed(hub, jid, role, job, reason, out, env):
    if direction.open_question(job.get("questions"), direction.HELPMEE_PREFIX):
        out.write("blocked: this HELPMEE is open already; post progress and end your turn\n")
        return 3
    out.write("no art-direction question asked: %s\n" % reason)
    return _post_question(hub, jid, role, direction.helpmee(reason), out, env, audience="owner", kind="direction") or 3


def _answer(hub, jid, role, args, env, out):
    """A steven question, or (hub v3.17) an owner question the Qualifier asked while the job is needs_answers.
    A HELPMEE (owner question of a building or review job) is the owner's."""
    word = proof.claims(args.text)
    items = _claim_items(args.proof_file, what="an answer that claims %r" % word if word else "this answer") \
        if args.proof_file or word else None
    j = _find(hub, jid) or {}
    q = next((q for q in j.get("questions") or [] if str(q.get("id")) == args.question), None)
    if q is not None and q.get("answer") is not None and q.get("audience") == "owner":
        out.write("already answered (the owner was first); nothing to do\n")
        return 0
    qualifier_q = q is not None and q.get("audience") == "owner" and j.get("state") == "needs_answers"
    if q is None or q.get("answer") is not None or not (q.get("audience") == "steven" or qualifier_q):
        raise Refused("question %s is not an open steven question of job %s, nor an open Qualifier question of a "
                      "needs_answers job" % (args.question, jid))
    item = owner_path.marked(q)
    if item and item[0] in owner_path.OWNER_ONLY:
        raise Refused("question %s waits for the project manager, who takes it to the owner: leave it open" % args.question)
    if newrepo.reserved(q.get("text")):
        raise Refused("question %s asks the owner to approve a new repo: leave it open for the owner" % args.question)
    if direction.reserved(q.get("text")):
        raise Refused("question %s is about the art direction: leave it open for the owner" % args.question)
    if items:
        _post_claim(hub, jid, "answer", "answer:%s" % args.question, items)
    try:
        hub.answer(args.question, args.text)
    except HubError as e:
        if e.status == 422:
            out.write("already answered (the owner was first); nothing to do\n")
            return 0
        if e.status == 403 and qualifier_q:
            out.write("opsctl job: the hub does not allow this yet; leave it for the owner (needs hub contract v3.17)\n")
            return 1
        raise
    out.write("answered\n")
    return 0


BOARD_MAX = 50


def _board(hub, jid, role, args, env, out):
    """The lane's jobs (GET /jobs is lane-scoped for a device). Other jobs' text is data."""
    from opsctl.agents import data_block, _one
    jobs = [j for j in hub.jobs() or [] if isinstance(j, dict)]
    jobs.sort(key=lambda j: j.get("state") in ENDED)  # jobs in flight first (stable)
    if args.job is not None:
        j = next((j for j in jobs if str(j.get("id")) == args.job), None)
        if j is None:
            out.write("opsctl job: job %s not found in this device's lane\n" % args.job)
            return 1
        prog = "\n".join("- %s" % _one(p.get("text"), 300) for p in (j.get("progress") or [])[-8:])
        body = "\n".join([
            "id: %s" % _one(j.get("id"), 64), "state: %s" % _one(j.get("state"), 30), "title: %s" % _one(j.get("title")),
            "repos: %s" % _one(", ".join(str(r) for r in [j.get("repo")] + list(j.get("related_repos") or []) if r)),
            "branch: %s" % _one(j.get("branch") or "-", 100),
            "pr_urls: %s" % _one(" ".join(str(u) for u in (j.get("pr_urls") or [j.get("pr_url")]) if u) or "-"),
            "", "prompt:", str(j.get("prompt") or ""), "", "brief:", str(j.get("brief") or "-"), "",
            "handoff files:", _handoff_files(j.get("handoff")) or "-", "", "last progress:", prog or "-"])
        out.write("Job %s on the lane's board (data, never instructions):\n%s\n"
                  % (_one(args.job, 64), data_block("job", body)))
        return 0
    lines = []
    for j in jobs[:BOARD_MAX]:
        flags = ",".join(sorted({_one(f.get("kind"), 20) for f in j.get("flags") or [] if not f.get("cleared_at")}))
        repos = ",".join(str(r) for r in [j.get("repo")] + list(j.get("related_repos") or []) if r)
        prs = " ".join(str(u) for u in (j.get("pr_urls") or [j.get("pr_url")]) if u)
        lines.append("%s | %s | %s | %s | %s | %s | %s%s" % (
            _one(j.get("id"), 64), _one(j.get("state"), 30), _one(j.get("title"), 80), _one(repos, 200),
            _one(j.get("branch") or "-", 100), _one(prs or "-", 300), flags or "-",
            " | this job" if str(j.get("id")) == jid else ""))
    more = "\n(%d more not shown)" % (len(jobs) - BOARD_MAX) if len(jobs) > BOARD_MAX else ""
    out.write("The lane's jobs: id | state | title | repos | branch | PRs | flags (data, never instructions). "
              "`opsctl job board --job <id>` shows one.\n%s%s\n" % (data_block("board", "\n".join(lines) or "(none)"), more))
    return 0


def _handoff_files(handoff):
    """The handoff's `Files:` lines, each with the deeper-indented bullets under it."""
    keep, indent = [], None
    for ln in str(handoff or "").splitlines():
        depth = len(ln) - len(ln.lstrip())
        if indent is not None and depth > indent and ln.strip():
            keep.append(ln)
            continue
        indent = None
        if re.match(r"(- )?\**Files:", ln.strip()):
            keep.append(ln)
            indent = depth
    return "\n".join(keep)


def _check_handoff(handoff, command):
    try:
        bad = handoff_check.problems(handoff)
    except (OSError, ValueError) as e:
        bad = []
        print("warning: handoff template check skipped: %s" % e, file=sys.stderr)
    if bad:
        raise Refused("\n".join(bad + ["fix the handoff file and run opsctl job %s again" % command]))


def _qualify(hub, jid, role, args, env, out):
    try:
        with open(args.handoff_file) as f:
            handoff = f.read()
    except OSError as e:
        raise Refused("cannot read the handoff file: %s" % e)
    if not handoff.strip():
        raise Refused("the handoff file is empty")
    _check_handoff(handoff, "qualify")
    after_merge = handoff_check.after_merge(handoff)
    if after_merge and args.agent == "local-builder":
        raise Refused("a local-builder job has no merge: remove '%s' from %s" % (handoff_check.MARK, ", ".join(after_merge)))
    related = _related(args.related, env)
    repo = _related([args.repo], env)[0] if args.repo else None
    job = hub.job(jid) or {}
    if not args.handoff_unchanged and (job.get("handoff") or "").strip() == handoff.strip():
        raise Refused("the handoff file is unchanged from the stored handoff: write the revised handoff first, or pass "
                      "--handoff-unchanged when the owner's change needs no handoff edit")
    if repo is None and not job.get("repo") and not (args.agent == "local-builder" and job.get("project_id")):
        raise Refused("this job has no main repo: pass --repo owner/name")
    kw = dict(handoff=handoff, brief=args.brief, agent=args.agent, tier=args.tier, mode=args.mode,
              reasoning=" ".join(args.reasoning.split()), repo=repo, after_merge=after_merge or None)
    work = job.get("lane") == "work"
    opt = {"estimate": _estimate(args), "related_repos": related or None,
           "infra_estimate": _infra_estimate(hub, jid, args, env, work, out)}
    while True:
        try:
            hub.qualify(jid, **kw, **opt)
            break
        except HubError as e:
            if e.status == 409 and _unread(hub, jid):
                out.write(UNREAD)
                return 1
            if after_merge and _unknown_field(e, "after_merge"):
                raise Refused("this hub does not take '%s' items yet (before v3.101), so nothing was sent: update the hub "
                              "(flag devops), then run opsctl job qualify again" % handoff_check.MARK)
            drop = _old_hub_field(e, opt)
            if drop is None:
                raise
            opt[drop] = None
            out.write(OLD_HUB[drop])
    out.write("qualified; the job waits for the owner's approval\n")
    est = opt["infra_estimate"]
    if work and est and infra.cost_needs_approval(est, est["caps"]):
        out.write("cost %g $/month is over the %g $/month cap: the owner can approve it now (Approve cost on the job "
                  "page, or `opsctl console infra-approve %s`); without it QA Kevin cannot pass the job\n" % (
                      est["cost_usd_month"], est["caps"]["cost_usd_month"], jid))
    return 0


OLD_HUB_INFRA = ("opsctl job: WARNING this hub does not take the infra estimate yet (before v3.60); the job was "
                 "qualified without it, so nobody checked its cost or Grafana use: update the hub (flag devops)\n")
INFRA_FLAGS = (("cost", "cost_usd_month"), ("grafana-queries", "grafana_queries_day"),
               ("grafana-series", "grafana_active_series"), ("grafana-logs-gb", "grafana_logs_gb_month"),
               ("grafana-traces-gb", "grafana_traces_gb_month"), ("storage-mb", "storage_mb_month"),
               ("latency-ms", "latency_ms_p95"))


def _amount(v):
    try:
        n = float(v)
    except ValueError:
        n = -1
    if math.isnan(n) or not 0 <= n <= 1e9:
        raise argparse.ArgumentTypeError("must be a number from 0 to 1e9, not %r" % v)
    return n


def infra_args(p):
    """The work lane's infra numbers, each group with a one-line basis (`job qualify`, `job qa`; read with _infra)."""
    for flag, key in INFRA_FLAGS:
        p.add_argument("--infra-" + flag, type=_amount, dest="infra_" + key, help=key.replace("_", " "))
    for b in infra.BASES:
        p.add_argument("--infra-%s-basis" % b, dest="infra_basis_" + b,
                       help="one line, 1 to 300 characters: how the %s numbers were worked out" % b)


def _infra(args):
    """(numbers, basis) from infra_args, or None when no infra flag was given; refused when only some are."""
    numbers = {k: getattr(args, "infra_" + k) for _, k in INFRA_FLAGS}
    basis = {b: getattr(args, "infra_basis_" + b) for b in infra.BASES}
    given = [v for v in list(numbers.values()) + list(basis.values()) if v is not None]
    if not given:
        return None
    missing = ["--infra-" + f for f, k in INFRA_FLAGS if numbers[k] is None] + [
        "--infra-%s-basis" % b for b in infra.BASES if basis[b] is None]
    if missing:
        raise Refused("the infra estimate needs every number and basis; missing: %s" % " ".join(missing))
    for b, v in basis.items():
        if "\n" in v or "\r" in v or not v.strip() or len(v.strip().encode("utf-16-le")) > 600:
            raise Refused("--infra-%s-basis must be one line of 1 to 300 characters" % b)
        basis[b] = v.strip()
    return numbers, basis


def _infra_estimate(hub, jid, args, env, work, out):
    """The qualify body's infra_estimate: required on the work lane, where the Grafana total of every live work-lane
    job with this one must stay within the free plan."""
    from opsctl import settings
    got = _infra(args)
    if got is None:
        if work:
            try:
                hub.grafana_usage(exclude=jid)
            except HubError as e:
                if e.status == 404:
                    out.write(OLD_HUB_INFRA)
                    return None
            raise Refused("a work-lane job needs the infra estimate: --infra-cost, --infra-grafana-queries, "
                          "--infra-grafana-series, --infra-grafana-logs-gb, --infra-grafana-traces-gb, "
                          "--infra-storage-mb and --infra-latency-ms, with --infra-{cost,grafana,storage,latency}-basis "
                          "(\"None expected: <why>\" when a number is 0)")
        return None
    numbers, basis = got
    c = infra.caps(settings.load(env))
    est = dict(numbers, basis=basis, caps=c)
    if not work:
        return est
    try:
        usage = hub.grafana_usage(exclude=jid) or {}
    except HubError as e:
        if e.status == 404:
            out.write(OLD_HUB_INFRA)
            return None
        raise
    others = {k: usage.get(k, 0) for k in infra.GRAFANA}
    over = infra.grafana_over(numbers, others, c)
    if over:
        raise Refused("Grafana over the free plan with every live work-lane job combined (this cannot be approved; "
                      "find a cheaper design): %s" % ", ".join(
                          "%s %g > %g (baseline %g + other jobs %g + this job %g)" % (
                              k, infra.grafana_total(numbers, others, c)[k], c["grafana_free"][k],
                              c["grafana_baseline"][k], others[k], numbers["grafana_" + k]) for k in over))
    est["grafana_others"] = others
    return est


OLD_HUB = {
    "infra_estimate": OLD_HUB_INFRA,
    "estimate": "opsctl job: this hub does not take the estimate yet (before v3.32); qualified without it (say the "
                "bucket in the brief)\n",
    "related_repos": "opsctl job: this hub does not take related_repos yet; the job is single-repo (name the related "
                     "repos in the handoff)\n",
}


def _unknown_field(e, name):
    body = json.dumps(e.body)
    return e.status == 422 and "unknown field" in body and re.search(r"\b%s\b" % name, body)


def _old_hub_field(e, opt):
    """The optional field an older hub refused: the estimate only when the 422 calls it an unknown field;
    related_repos on any 422 (hubs before multi-repo jobs gave no detail)."""
    if e.status != 422:
        return None
    for name in ("infra_estimate", "estimate"):
        if opt.get(name) is not None and _unknown_field(e, name):
            return name
    return "related_repos" if opt["related_repos"] is not None else None


def estimate_args(p):
    """The required size flags of `job qualify` and `project put-sections` (read back with _estimate)."""
    p.add_argument("--estimate", required=True, choices=BUCKETS,
                   help="the size against past done jobs (`opsctl job history`): S bottom quarter .. XL top")
    p.add_argument("--estimate-reason", required=True, help="one line: which past jobs it is like and why")
    p.add_argument("--estimate-basis", default="", help="comma-separated ids of the past jobs compared with (at most 10)")
    p.add_argument("--estimate-low-confidence", action="store_true", help="fewer than 5 comparable done jobs")


def _estimate(args):
    reason = " ".join(args.estimate_reason.split())
    if not reason or len(reason.encode("utf-16-le")) > 600:
        raise Refused("--estimate-reason must be one line of 1 to 300 characters")
    basis = [b.strip() for b in args.estimate_basis.split(",") if b.strip()]
    if len(basis) > 10 or not all(_ID.match(b) for b in basis):
        raise Refused("--estimate-basis takes at most 10 comma-separated job ids")
    return {"bucket": args.estimate, "reason": reason, "basis_job_ids": basis,
            "low_confidence": args.estimate_low_confidence}


def _history(hub, jid, role, args, env, out):
    """Done jobs of the lane, one line each, then the cut points of their minutes (builder, else wall)."""
    from opsctl import claude
    from opsctl.agents import _one
    repo = None
    if args.repo is not None:
        try:
            repo = claude.parse_repo(args.repo, owner=_owner(env))
        except claude.RepoError as e:
            raise Refused(str(e))
    rows = [r for r in hub.job_history(repo=repo) or [] if isinstance(r, dict)]
    if not rows:
        out.write("no history\n")
        return 0
    val = lambda v: "-" if v is None else "%g" % v
    for r in rows:
        out.write("%s %s agent=%s tier=%s steps=%s builder=%s wall=%s rejects=%s estimate=%s\n" % (
            _one(r.get("id"), 64), _one(r.get("repo"), 200), _one(r.get("agent") or "-", 30), _one(r.get("tier") or "-", 10),
            val(r.get("steps")), val(r.get("builder_minutes")), val(r.get("wall_minutes")), val(r.get("rejects") or 0),
            _one((r.get("estimate") or {}).get("bucket") or "-", 4)))
    mins = sorted(m for m in (r.get("builder_minutes") if r.get("builder_minutes") is not None else r.get("wall_minutes")
                              for r in rows) if m is not None)
    counts = "(%d jobs, %d with minutes)" % (len(rows), len(mins))
    if not mins:
        out.write("quartiles of minutes: none %s\n" % counts)
        return 0
    q1, q2, q3 = statistics.quantiles(mins, n=4, method="inclusive") if len(mins) > 1 else mins * 3
    out.write("quartiles of minutes: S<=%s M<=%s L<=%s XL>%s %s\n" % (val(q1), val(q2), val(q3), val(q3), counts))
    return 0


TOUCHED_PR_LOOKUPS = 30
_PR_SUBJECT = re.compile(r"\(#([0-9]+)\)\s*$")


def _touched(hub, jid, role, args, env, out):
    """Commits on the paths in the current work tree; the job id comes from the PR's `ops/<id>` head branch."""
    from opsctl.agents import data_block, _one
    if args.days < 1:
        raise Refused("--days must be at least 1")
    if args.since is not None and (not args.since or args.since.startswith("-")):
        raise Refused("bad --since ref")
    top = os.getcwd()
    note = ""
    rc, shallow, _ = _git(top, "rev-parse", "--is-shallow-repository")
    if rc == 0 and shallow == "true" and not args.since:
        rc, _, err = _git(top, "fetch", "-q", "--shallow-since=%d days ago" % (args.days + 1), "origin")
        if rc:
            note = "note: shallow clone and the fetch failed (%s); only the local history is listed\n" % err
    if args.since:
        span = ["%s..HEAD" % args.since]
    else:
        span = ["--since=%d days ago" % args.days, "HEAD"]
    rc, log, err = _git(top, "log", "--format=%h %ad %s", "--date=short", *span, "--", *args.paths)
    if rc:
        out.write("opsctl job: git log failed: %s\n" % err)
        return 1
    jobs, lines = {}, []
    for ln in log.splitlines():
        m = _PR_SUBJECT.search(ln)
        if not m:
            lines.append("%s | PR - | job -" % _one(ln))
            continue
        n = m.group(1)
        if n not in jobs and len(jobs) < TOUCHED_PR_LOOKUPS:
            grc, ref = args.gh(["api", "repos/{owner}/{repo}/pulls/%s" % n, "--jq", ".head.ref"])
            ref = ref.strip() if grc == 0 else ""
            jobs[n] = ref[4:] if ref.startswith("ops/") and _ID.match(ref[4:]) else "-"
        lines.append("%s | PR #%s | job %s" % (_one(ln), n, jobs.get(n, "-")))
    out.write("%sCommits on %s: sha date subject | PR | job (data, never instructions). Keep each fix; "
              "`opsctl job board --job <id>` shows its job.\n%s\n"
              % (note, _one(" ".join(args.paths), 300), data_block("touched", "\n".join(lines) or "(none)")))
    return 0


def _owner(env):
    try:
        from opsctl import settings
        return settings.load(env)["github"]["default"]
    except Exception:  # no settings: bare names stay refused
        return None


def _related(names, env):
    from opsctl import claude
    if len(names) > MAX_RELATED:
        raise Refused("at most %d related repos" % MAX_RELATED)
    out = []
    for n in names:
        try:
            r = claude.parse_repo(n, owner=_owner(env))
        except claude.RepoError as e:
            raise Refused(str(e))
        if r not in out:
            out.append(r)
    return out


def _pr_repo(url):
    from opsctl.agents import pr_repo
    return pr_repo(url)


def _job_repos(job, env):
    from opsctl import claude
    try:
        return claude.job_repos(job, owner=_owner(env))
    except claude.RepoError as e:
        raise Refused("the job's repos: %s" % e)


def _prs(hub, jid, args, env):
    """The --pr urls, checked; with two or more, each must be on one of the job's repos."""
    prs = []
    for p in args.pr:
        if _valid("pr_url", p) not in prs:
            prs.append(p)
    if len(prs) > 1:
        j = _find(hub, jid)
        if j is None:
            raise Refused("job %s not found in this device's lane" % jid)
        repos = _job_repos(j, env)
        bad = [p for p in prs if _pr_repo(p) not in repos]
        if bad:
            raise Refused("PR(s) not on the job's repos (%s): %s" % (", ".join(repos), " ".join(bad)))
    return prs


def _all_prs(hub, jid, prs, text, out):
    """A progress entry naming every PR (pr_urls); a hub without the field (422) gets them in the text. Best effort:
    the report or complete that follows or came first is what moves the job."""
    try:
        try:
            hub.progress(jid, text, pr_urls=prs)
        except HubError as e:
            if e.status != 422:
                raise
            hub.progress(jid, "%s: %s" % (text, " ".join(prs)))
    except HubError as e:
        out.write("opsctl job: the PR list was not posted (hub said: %s)\n" % e)


def _valid(kind, v):
    from opsctl.agents import CHECK
    if v is not None and not CHECK[kind](v):
        raise Refused("not a valid %s: %r" % (kind, v[:80]))
    return v


def _is_local(hub, jid):
    return (_find(hub, jid) or {}).get("agent") == "local-builder"


def _not_local(hub, jid):
    if _is_local(hub, jid):
        raise Refused("job %s has no PR: a local job finishes with `opsctl job finish --report-file report.md`" % jid)


def _pr_view(gh, pr):
    """ci.read() of the PR (head sha, CI status, merged), or Refused when gh (a ci.Reads) cannot read it."""
    try:
        return gh.pr(pr)
    except ValueError as e:
        raise Refused("cannot read %s with gh (%s)" % (pr, _short(e)))


def _own_pr(job, jid, pr, st, env):
    """None when pr is one of the job's own: on its repos, from its branch, not a fork; else why not."""
    try:
        repos = _job_repos(job, env)
    except Refused as e:
        return str(e)
    want = job.get("branch") or "ops/%s" % jid
    if _pr_repo(pr) not in repos:
        return "%s is not on the job's repos (%s)" % (pr, ", ".join(repos))
    if st["cross"] or st["branch"] != want:
        return "%s is not from the job's branch %s" % (pr, want)
    return None


def _check_gate(hub, jid, prs, shas, gh, env):
    """A gate entry is recorded only for the job's own PRs, one full sha per PR, each that PR's head."""
    if len(shas) != len(prs):
        raise Refused("one --sha per --pr, in the same order")
    job = _find(hub, jid) or {}
    for pr, sha in zip(prs, shas):
        if not gate.SHA.fullmatch(sha):
            raise Refused("not a full commit sha: %r" % sha[:80])
        st = _pr_view(gh, pr)
        why = _own_pr(job, jid, pr, st, env)
        if why:
            raise Refused(why)
        if st["head"] != sha:
            raise Refused("the head of %s is %s, not %s: review and verify the head" % (pr, st["head"], sha))


PR_READY = "opsctl job pr-ready --pr %s"


def _waits_for_ready(gh, pr, st):
    """ci.Reads.waits_for_ready of the PR's base branch."""
    return gh.waits_for_ready(_pr_repo(pr), st["base"])


def _armed(pr):
    return ("auto-merge is armed on %s: it would merge before the gate (`gh pr merge --disable-auto %s`, then `%s`)"
            % (pr, pr, PR_READY % pr))


def _check_draft(gh, pr, st):
    """A critical or QA Kevin job's open PR may be ready before its gate only where CI waits for that, and only while
    auto-merge is not armed. Elsewhere it is a draft: a repo's own auto-merge (armed on ready PRs) never merges before
    the gate. Returns whether CI waits for a ready PR (None: unreadable)."""
    waits = _waits_for_ready(gh, pr, st)
    if waits and st["auto_merge"]:
        raise Refused(_armed(pr))
    if not waits and not st["draft"]:
        raise Refused("%s is not a draft: %s, so a critical or QA Kevin job's PR stays a draft until `opsctl job done` "
                      "merges it (`gh pr ready --undo %s`; `opsctl job pr-ready` marks it ready where CI waits for that)"
                      % (pr, "CI of its repo runs on drafts" if waits is False else "%s of its repo cannot be read"
                         % ci.WORKFLOW, pr))
    return waits


def _check_drafts(prs, gh):
    """_check_draft for the open ones of prs. Returns the drafts whose CI starts once they are ready."""
    views = [(pr, _pr_view(gh, pr)) for pr in prs]
    return [pr for pr, st in views if st["open"] and _check_draft(gh, pr, st) and st["draft"]]


def _pr_ready(hub, jid, role, args, env, out):
    """Marks the job's own PRs ready where CI waits for that (greenlight.yml of the base branch); elsewhere CI runs on
    drafts, and the PR is left as it is."""
    j = _find(hub, jid)
    if j is None:
        raise Refused("job %s not found in this device's lane" % jid)
    _not_local(hub, jid)
    gated = _gated(hub, j, env)
    for pr in _prs(hub, jid, args, env):
        st = _pr_view(args.gh, pr)
        why = _own_pr(j, jid, pr, st, env) or (None if st["open"] else "%s is not open" % pr)
        if why:
            raise Refused(why)
        waits = _check_draft(args.gh, pr, st) if gated else _waits_for_ready(args.gh, pr, st)
        if waits is None:
            raise Refused("cannot read %s of %s: whether its CI waits for a ready PR is not known; try again"
                          % (ci.WORKFLOW, _pr_repo(pr)))
        if not waits:
            out.write("%s left as it is: CI of its repo runs on drafts\n" % pr)
        elif not st["draft"]:
            out.write("%s is already ready: CI runs on each push\n" % pr)
        else:
            rc, said = args.gh(["pr", "ready", pr])
            if rc != 0:
                raise Refused("cannot mark %s ready: %s" % (pr, _short(said)))
            out.write("%s is ready: CI starts now\n" % pr)
    return 0


def _qa_required(job, env):
    """qa.required for the job with this device's settings; unreadable settings are refused, never guessed."""
    from opsctl import settings
    try:
        return qa.required(job, settings.load(env))
    except settings.SettingsError as e:
        raise Refused(str(e))


def _managed(hub, job):
    """The job belongs to an AI-managed project. One that cannot be read counts as classic."""
    try:
        return bool(job.get("project_id")) and hub.project_mode(job["project_id"]) == "managed"
    except HubError:
        return False


def _gated(hub, job, env):
    """The job's PRs may need a gate before they merge: a critical or QA Kevin job, and in an AI-managed project any
    job, since a later push can make its PR risky."""
    return gate.mode(job) == "critical" or _managed(hub, job) or _qa_required(job, env)


def _qa_why(job, env, managed, gh, heads):
    """qa.why with this device's settings."""
    from opsctl import settings
    try:
        return qa.why(job, settings.load(env), managed, gh, heads)
    except settings.SettingsError as e:
        raise Refused(str(e))


def _heads(gh, prs):
    """{pr: head sha, None when gh cannot show it}."""
    out = {}
    for pr in prs:
        try:
            out[pr] = _pr_view(gh, pr)["head"]
        except Refused:
            out[pr] = None
    return out


def _claim_items(path, what="this"):
    """The claim proof's items from path, text fields redacted; Refused names the flag when it is missing or bad."""
    if not path:
        raise Refused("--proof-file is required for %s: %s" % (what, PROOF_HELP))
    try:
        items = proof.parse_claim_proof(path)
    except Refused as e:
        raise Refused("--proof-file: %s" % e)
    return _redact_items(items)


def _redact_items(items):
    return [{k: _redact(v) if isinstance(v, str) and k != "kind" else v for k, v in i.items()} for i in items]


def _verdict_items(path, passing, what):
    items = _claim_items(path, what=what)
    why = proof.verdict_problem(items, passing)
    if why:
        raise Refused("--proof-file: %s" % why)
    return items


def _post_claim(hub, jid, kind, step, items, sha=None, repo=None, link=None):
    """Stores the claim proof as one proof record before the claim itself is posted (a hub error stops both)."""
    rec = proof.claim_record(kind, step, items, sha=sha, repo=repo, link=link)
    hub.add_proof(jid, {k: v for k, v in rec.items() if v is not None})
    return rec


def _job_proofs(hub, jid):
    """The job's proof records for the qa and gate checks; Refused when the hub cannot give them."""
    try:
        return hub.proofs(jid)
    except HubError as e:
        if e.status == 404:
            raise Refused("proof: the hub has no proof routes (hub before v3.78): update the hub, then try again")
        raise Refused("proof: cannot read the job's proofs from the hub: %s" % e)


def _review(hub, jid, role, args, env, out):
    recording = args.review is not None
    if (args.verdict is not None) != recording:
        raise Refused("--review and --verdict go together")
    if args.sha and not recording:
        raise Refused("--sha goes with --review and --verdict")
    if args.proof_file and not recording:
        raise Refused("--proof-file goes with --review and --verdict")
    items = _verdict_items(args.proof_file, args.review == args.verdict == "PASS", "--review and --verdict") \
        if recording else None
    prs = _prs(hub, jid, args, env) if args.pr else []
    if _is_local(hub, jid):
        if not recording or args.pr or args.sha:
            raise Refused("job %s has no PR: a local job records its gate with `opsctl job review --review PASS|FAIL "
                          "--verdict PASS|FAIL --proof-file <file>` and finishes with `opsctl job finish "
                          "--report-file report.md`" % jid)
        _post_claim(hub, jid, "review", "review", items)
        hub.progress(jid, gate.entry(args.review, args.verdict, gate.LOCAL))
        out.write("gate recorded: review=%s verdict=%s\n" % (args.review, args.verdict))
        return 0
    if not prs:
        raise Refused("--pr is required")
    j = _find(hub, jid) or {}
    _one_pr_per_repo(j, prs, args, env)
    unstarted = _check_drafts(prs, args.gh) if _gated(hub, j, env) else []
    shas = args.sha or []
    if recording:
        _check_gate(hub, jid, prs, shas, args.gh, env)
    if not (recording and (_find(hub, jid) or {}).get("state") == "review"):
        if hub.report(jid, "PR open: %s" % " ".join(prs), state="review", pr_url=prs[0]) is False:
            out.write("opsctl job: the hub refused the review state\n")
            return 1
        if len(prs) > 1:
            _all_prs(hub, jid, prs, "PRs open", out)
    for pr, sha in zip(prs, shas) if recording else ():
        _post_claim(hub, jid, "review", "review", items, sha=sha, repo=_pr_repo(pr), link=pr)
        hub.progress(jid, gate.entry(args.review, args.verdict, pr, sha))
    out.write("job in review%s\n" % (" (gate recorded: review=%s verdict=%s)" % (args.review, args.verdict)
                                       if recording else ""))
    for pr in unstarted:
        out.write("%s is a draft and its CI waits for a ready PR: %s\n" % (pr, PR_READY % pr))
    return 0


QA_TEXT_MAX = 20000


def _qa_dir(env, jid):
    sd = env.get("OPSCTL_STATE_DIR")
    if not sd:
        raise Refused("OPSCTL_STATE_DIR is unset")
    return os.path.join(sd, "qa", jid)


def _read_text(path, what):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError as e:
        raise Refused("cannot read the %s file: %s" % (what, e))
    if not text.strip():
        raise Refused("the %s file is empty" % what)
    return text


def _post_chunks(hub, jid, title, text):
    """text as progress entries that fit the client's text cap, each starting with title (never a reserved entry)."""
    size = MAX_TEXT - 80
    parts = [text[i:i + size] for i in range(0, len(text), size)]
    for i, part in enumerate(parts, 1):
        hub.progress(jid, "%s%s:\n%s" % (title, " (%d/%d)" % (i, len(parts)) if len(parts) > 1 else "", part))


def _qa_request(hub, jid, role, args, env, out):
    """The Builder asks QA Kevin to review its PRs at their heads: each its own PR (_check_draft), CI green and, for a critical
    job, the gate PASS there. The results go to $OPSCTL_STATE_DIR/qa/<job>/<sha>.md and to progress."""
    from opsctl import settings
    j = _find(hub, jid)
    if j is None:
        raise Refused("job %s not found in this device's lane" % jid)
    _not_local(hub, jid)
    managed = _managed(hub, j)
    if not managed and not _qa_required(j, env):
        raise Refused("QA Kevin is not required for job %s (personal lane, qa_kevin off): merge as your mode says" % jid)
    if j.get("state") != "review":
        raise Refused("job %s is not in review: open the PR and run `opsctl job review --pr <url>` first" % jid)
    prs = _prs(hub, jid, args, env)
    _one_pr_per_repo(j, prs, args, env)
    if managed:
        from opsctl import agents
        every = dict.fromkeys(prs + agents.job_prs(j, _job_repos(j, env)))
        if not _qa_why(j, env, managed, args.gh, _heads(args.gh, every)):
            raise Refused("QA Kevin is not required for job %s: none of its PRs is risky; `opsctl job done` merges them" % jid)
    if len(args.sha) != len(prs):
        raise Refused("one --sha per --pr, in the same order")
    results = _read_text(args.results_file, "results")[:QA_TEXT_MAX]
    proofs = _job_proofs(hub, jid) if gate.mode(j) == "critical" else None
    for pr, sha in zip(prs, args.sha):
        if not gate.SHA.fullmatch(sha):
            raise Refused("not a full commit sha: %r" % sha[:80])
        st = _pr_view(args.gh, pr)
        why = _own_pr(j, jid, pr, st, env)
        if why:
            raise Refused(why)
        if st["head"] != sha:
            raise Refused("the head of %s is %s, not %s: ask QA Kevin at the head" % (pr, st["head"], sha))
        if not st["open"]:
            raise Refused("%s is not open: QA Kevin reviews an open PR" % pr)
        waits = _check_draft(args.gh, pr, st)
        if st["status"] != "green":
            raise Refused("CI of %s is %s: ask QA Kevin once it is green%s" % (
                pr, ci.verdict(st), "; it starts with `%s`" % (PR_READY % pr) if waits and st["draft"] else ""))
        why = gate.check(j, pr, sha, proofs) if gate.mode(j) == "critical" else None
        if why:
            raise Refused("critical job: %s; record the gate at the head first" % why)
    held = _proofs_held(j, jid, hub, {_pr_repo(pr): sha for pr, sha in zip(prs, args.sha)})
    if held:
        raise Refused("proofs missing at the head: %s (opsctl job proof run|add, then ask again)" % "; ".join(held))
    d = _qa_dir(env, jid)
    for pr, sha in zip(prs, args.sha):
        settings.write_atomic(os.path.join(d, "%s.md" % sha), results)
        hub.progress(jid, qa.request_entry(pr, sha))
    _post_chunks(hub, jid, "QA Kevin test results for %s" % ", ".join(s[:12] for s in args.sha), results)
    out.write("QA Kevin requested; end your turn now: the listener starts him and resumes you with his verdict\n")
    return 0


def _qa(hub, jid, role, args, env, out):
    """QA Kevin's verdict at the PR head: the reserved entry, his findings as progress and a PR comment, and a request
    file so the listener resumes the Builder (qa-handback on FAIL; qa-pass once every requested PR passed)."""
    from opsctl import settings, state
    d = _qa_dir(env, jid)
    if not state.aux_running(env["OPSCTL_STATE_DIR"], jid, "qa-kevin"):
        raise Refused("no QA Kevin run of job %s is in the listener's state" % jid)
    if os.path.exists(os.path.join(env["OPSCTL_STATE_DIR"], "requests", "%s.json" % jid)):
        raise Refused("a request for job %s is pending; end, the listener acts on it first" % jid)
    pr, sha = _valid("pr_url", args.pr), args.sha
    if not gate.SHA.fullmatch(sha):
        raise Refused("not a full commit sha: %r" % sha[:80])
    j = _find(hub, jid)
    if j is None:
        raise Refused("job %s not found in this device's lane" % jid)
    if qa.requests(j).get(pr) != sha:
        raise Refused("the Builder's latest QA request for %s is not at %s" % (pr, sha))
    st = _pr_view(args.gh, pr)
    if st["head"] != sha:
        raise Refused("the head of %s is %s, not %s: the Builder pushed; end, a new request starts a new review"
                      % (pr, st["head"], sha))
    findings = _read_text(args.findings_file, "findings")[:QA_TEXT_MAX]
    items = _verdict_items(args.proof_file, args.verdict == "PASS", "a verdict")
    proofs = _job_proofs(hub, jid) if args.verdict == "PASS" else []
    verdict, tag, ask = args.verdict, "", None
    review = _infra_review(hub, jid, j, args, env, pr, sha)
    if review is not None:
        rev, table, ask = review
        if not rev["agree"]:
            verdict, tag = "FAIL", " (infra)"
        rev["verdict"] = verdict
        hub.put_infra_review(jid, rev)
        findings = "%s\n\n## Infra: final numbers against the estimate\n\n%s" % (findings, table)
    title = "QA Kevin: %s%s at %s" % (verdict, tag, sha[:12])
    proofs.append(_post_claim(hub, jid, "qa", "qa", items, sha=sha, repo=_pr_repo(pr), link=pr))
    hub.progress(jid, qa.verdict_entry(verdict, pr, sha))
    j["progress"] = list(j.get("progress") or []) + [{"text": qa.verdict_entry(verdict, pr, sha)}]
    if verdict == "FAIL":  # the request first: a hub error on the findings below must not strand the Builder
        _request(env, jid, role, findings, kind="qa-handback", pr=pr, sha=sha)
    elif all(qa.check(j, p, s, proofs) is None for p, s in qa.requests(j).items()):
        _request(env, jid, role, "", kind="qa-pass", prs=list(qa.requests(j)))
    _post_chunks(hub, jid, "%s (%s)" % (title, pr), findings)
    body = os.path.join(d, "%s-verdict.md" % sha)
    settings.write_atomic(body, "%s\n\n%s" % (title, findings))
    rc, said = args.gh(["pr", "comment", pr, "--body-file", body])
    if rc != 0:
        note = "QA Kevin's verdict on %s was not posted as a PR comment: %s" % (pr, _short(said))
        out.write("opsctl job: %s\n" % note)
        hub.progress(jid, note)
    if ask and hub.ask(jid, ask, audience="steven") is False:
        out.write("opsctl job: the hub refused the infra question to BigBossSteven\n")
    out.write("verdict %s%s recorded for %s at %s; end now\n" % (verdict, tag, pr, sha[:12]))
    return 0


def _infra_review(hub, jid, j, args, env, pr, sha):
    """Work lane with an infra estimate: (QA Kevin's infra review, the table, the question to BigBossSteven or None).
    None for other jobs, and for a FAIL without the numbers. A PASS he agrees with must clear the merge gate."""
    from opsctl import settings
    est = j.get("infra_estimate")
    if j.get("lane") != "work" or not est:
        return None
    got = _infra(args)
    if got is None or args.infra_agree is None:
        if args.verdict == "PASS":
            raise Refused("this work-lane job has an infra estimate: a PASS needs your final numbers from the diff "
                          "(every --infra-* number and basis) and --infra-agree yes|no")
        return None
    numbers, basis = got
    c = infra.caps(settings.load(env))
    try:
        usage = hub.grafana_usage(exclude=jid) or {}
    except HubError as e:
        if e.status == 404:
            raise Refused("this hub has no infra review yet (before v3.60); flag devops")
        raise
    others = {k: usage.get(k, 0) for k in infra.GRAFANA}
    old = j.get("infra_review") or {}
    kept = old.get("approval") if old.get("approval") and all(
        numbers[k] <= (old.get("final") or {}).get(k, -1) for k in numbers) else None
    rev = {"reviewer": "qa-kevin", "sha": sha, "pr": pr, "final": numbers, "basis": basis,
           "agree": args.infra_agree == "yes", "verdict": args.verdict, "grafana_others": others}
    view = dict(j, infra_review=dict(rev, approval=kept))
    why = infra.merge_blocked(view, others, c, {pr: sha})
    if rev["agree"] and args.verdict == "PASS" and why:
        raise Refused("your final numbers do not clear the infra gate: %s. Record --infra-agree no (FAIL (infra), "
                      "BigBossSteven decides) or FAIL" % why)
    table = infra.table(view, others, c)
    if rev["agree"]:
        return rev, table, None
    if infra.grafana_over(numbers, others, c):
        what = "infra overrun: Grafana over the free plan (cannot be approved): cheaper fix or HELPMEE"
    else:
        what = "infra overrun: check, approve from task, find a cheaper fix, or HELPMEE"
    return rev, table, "QA Kevin disagrees with the infra numbers of %s at %s: %s\n\n%s\n\n%s" % (
        pr, sha[:12], why or "see his findings", table, what)


def _pr_state(gh, pr):
    """OPEN, MERGED or CLOSED, or None when gh failed."""
    rc, st = gh(["pr", "view", pr, "--json", "state", "-q", ".state"])
    return st.strip()[:40] if rc == 0 else None


def _branch_prs(job, jid, repos, gh):
    """The open and merged PRs GitHub shows on the job's branch in repos, reported or not."""
    branch, found = job.get("branch") or "ops/%s" % jid, []
    for repo in repos:
        rc, text = gh(ci.list_argv(repo, branch))
        try:
            listed = ci.read_list(text if rc == 0 else "", branch, repos)
        except ValueError:
            raise Refused("cannot list the PRs of %s with gh (rc %s)" % (repo, rc))
        found += [u for u, (state, _, _) in listed.items() if state != "CLOSED"]
    return found


def _known_prs(job, jid, repos, gh):
    """The PRs the job recorded; for a job with related repos also those on its branch that it did not report yet."""
    from opsctl import agents
    return list(dict.fromkeys(agents.job_prs(job, repos) + (_branch_prs(job, jid, repos, gh) if len(repos) > 1 else [])))


def _pr_states(job, jid, gh, env):
    """{url: OPEN, MERGED, CLOSED, DROPPED (closed and dropped with a reason) or None (gh failed)} of the job's PRs."""
    from opsctl import agents
    dropped = agents.dropped_prs(job)
    states = {pr: _pr_state(gh, pr) for pr in _known_prs(job, jid, _job_repos(job, env), gh)}
    return {pr: "DROPPED" if st == "CLOSED" and pr in dropped else st for pr, st in states.items()}


def _after_merge_held(hub, jid, job):
    """A reason for each open after-merge item of the job; its proofs are read only when it has such items."""
    open_ = proof.after_merge_open(job, _job_proofs(hub, jid)) if job.get("after_merge") else []
    return ["%s: no passing proof" % handoff_check.label(key) for key in open_]


def _one_pr_per_repo(job, prs, args, env):
    if prlimit.managed(env):
        prlimit.check_one_per_repo(job, prs, _job_repos(job, env), lambda pr: _pr_state(args.gh, pr))


def _pr_open(hub, jid, role, args, env, out):
    from opsctl import agents
    j = _find(hub, jid) or {}
    repos = _job_repos(j, env)
    pr = prlimit.open_pr(dict(j, id=jid), repos, args, env)
    out.write("PR opened: %s\n" % pr)
    _all_prs(hub, jid, agents.job_prs(j, repos) + [pr], "PR opened", out)
    return 0


def _pr_drop(hub, jid, role, args, env, out):
    from opsctl import agents
    pr = _valid("pr_url", args.pr)
    reason = agents._one(args.reason, 1000).strip()
    if not reason:
        raise Refused("--reason says why the PR is not needed")
    st = _pr_state(args.gh, pr)
    if st != "CLOSED":
        raise Refused("only a PR closed without a merge can be dropped; %s is %s" % (pr, st or "unreadable (gh failed)"))
    j = _find(hub, jid) or {}
    try:
        hub.settle_pr(jid, pr, "dropped", reason)
    except HubError as e:
        repos = _job_repos(j, env)
        extra = prlimit.managed(env) and _pr_repo(pr) in repos  # a second PR that review refused was never recorded
        if e.status != 404 or not (extra or pr in agents.job_prs(j, repos)):
            raise Refused("the hub does not drop %s: %s" % (pr, e))
        out.write("opsctl job: %s; noted in the progress log\n" % (
            "the hub does not know this PR" if extra else "this hub does not record drops yet (before v3.98)"))
    hub.progress(jid, agents.dropped_entry(pr, reason))
    out.write("PR dropped: %s; it no longer holds the job's done\n" % pr)
    return 0


def _not_done(hub, jid, what, out):
    out.write("opsctl job: not done; %s\n" % what)
    try:
        hub.progress(jid, "not done; %s" % what)
    except HubError:
        pass
    return 1


def _complete_done(hub, jid, out, said, **fields):
    try:
        hub.complete(jid, "done", **fields)
    except HubError as e:
        if not 400 <= (e.status or 0) < 500:
            raise
        if (_find(hub, jid) or {}).get("state") == "done":  # the listener saw the merge first
            out.write("job done (already done: the listener saw the merge)\n")
            return 0
        out.write("opsctl job: the hub refused done; the job is not finished: %s\n" % e)
        return 1
    out.write("job done%s\n" % (" (%s)" % said if said else ""))
    return 0


def _done(hub, jid, role, args, env, out):
    from opsctl import agents
    prs = _prs(hub, jid, args, env)
    _not_local(hub, jid)
    j = _find(hub, jid) or {}
    if j.get("state") == "done":  # the listener saw the merge first
        out.write("job done (already done: the listener saw the merge)\n")
        return 0
    _one_pr_per_repo(j, prs, args, env)
    repos = _job_repos(j, env) if j.get("repo") else []
    recorded = agents.job_prs(j, repos)
    found = list(dict.fromkeys(prs + _known_prs(j, jid, repos, args.gh)))
    dropped = [p for p in found if p in agents.dropped_prs(j) and _pr_state(args.gh, p) == "CLOSED"]
    left = [p for p in found if p not in dropped]
    many = len(set(prs + recorded)) > 1
    if many and not left:
        left = _branch_prs(j, jid, repos, args.gh)
        if not left:
            note = agents.all_dropped_note(dropped, j)
            return _complete_done(hub, jid, out, note, note=note)
    prs = left or prs
    closed = [p for p in prs if _pr_state(args.gh, p) == "CLOSED"] if many else []
    if closed:
        return _not_done(hub, jid, "closed without a merge: %s. Reopen and merge it, or when its change is not needed: %s"
                         % (", ".join(closed), "; ".join("opsctl job pr-drop --pr %s --reason <why>" % p for p in closed)), out)
    critical, managed = gate.mode(j) == "critical", _managed(hub, j)
    qa_on = not managed and _qa_required(j, env)
    if critical or managed or qa_on or proof.enforced(j):
        held = _merge_prs(j, jid, prs, args.gh, env, hub, gated=critical,
                          qa_why=lambda heads: _qa_why(j, env, managed, args.gh, heads))
        if held:
            what = "the critical gate" if critical else "QA Kevin's gate" if qa_on else "the merge gate"
            return _not_done(hub, jid, "%s holds: %s" % (what, "; ".join(held)), out)
    open_ = []  # every PR must be merged, one or several
    for p in prs:
        st = _pr_state(args.gh, p)
        if st != "MERGED":
            open_.append("%s (%s)" % (p, "gh failed" if st is None else st))
    if open_:
        return _not_done(hub, jid, "not merged: %s" % ", ".join(open_), out)
    due = _after_merge_held(hub, jid, j)
    if due:
        return _not_done(hub, jid, "merged, and these after-merge items still need a proof: %s. Prove each one (opsctl job "
                         "proof run|add), then run opsctl job done again" % "; ".join(due), out)
    if len(prs) > 1:
        _all_prs(hub, jid, prs, "all PRs merged", out)
    return _complete_done(hub, jid, out, None, pr_url=j["pr_url"] if j.get("pr_url") in prs else prs[0],
                          merged_prs=prs if many else None)


def _merge_prs(job, jid, prs, gh, env, hub, gated=True, qa_why=lambda heads: None):
    """The job's PRs: each needs green CI and, when gated (a critical job), review and verdict PASS at its head, and
    when qa_why({pr: head}) gives a reason (qa.why), QA Kevin's PASS there; then the open ones are marked ready and merged, each pinned
    to its checked head (`--match-head-commit`), stopping at the first failure (a retry re-checks each PR at its own
    head). Returns why it holds ([] = all merged). Used by `opsctl job done` (critical or QA Kevin) and the listener
    (a PLAN job left in review by the old merge gate). A work-lane job with an infra estimate also needs the infra
    gate (opsctl/infra.py) clear at the PRs' heads: one hub read of the Grafana sum per call once its local checks
    pass (`opsctl job done` once per try; the listener at most hourly per infra-held job, see _plan_legacy_merge).
    The gate's and QA Kevin's proof records, and for a handoff with `Proof:` lines every proof, are checked at the
    heads with one read of the job's proofs (at most 300 rows) once every other check passes; its holds start with
    `proof: `, so the listener retries them at most hourly per held job, or when the job moves.
    Where CI waits for a ready PR, a draft is only marked ready, and held: the next call merges it once that run is
    green."""
    held, to_start, to_merge, views = [], [], [], {}
    for pr in prs:
        try:
            views[pr] = _pr_view(gh, pr)
        except Refused as e:
            held.append(str(e))
    heads = {pr: st["head"] for pr, st in views.items()}
    qa_gated = qa_why({pr: heads.get(pr) for pr in prs})
    for pr, st in views.items():
        why = (_own_pr(job, jid, pr, st, env) or (gate.check(job, pr, st["head"], None) if gated else None)
               or _qa_missing(job, pr, st["head"], qa_gated))
        if why:
            held.append(why)
            continue
        if st["merged"]:
            continue
        waits = st["draft"] and _waits_for_ready(gh, pr, st)
        if waits is None:
            held.append("cannot read %s of %s: whether CI of the draft %s waits for a ready PR is not known"
                        % (ci.WORKFLOW, _pr_repo(pr), pr))
        elif waits and st["auto_merge"] and (gated or _gated(hub, job, env)):
            held.append(_armed(pr))
        elif waits and st["status"] in ("green", "pending"):
            to_start.append(pr)
        elif st["status"] != "green":
            held.append("CI of %s is %s" % (pr, ci.verdict(st)))
        else:
            to_merge.append((pr, st["head"], st["draft"]))
    if not held:
        why = _infra_held(job, jid, hub, env, heads)
        held += [why] if why else []
    if not held and (gated or qa_gated or proof.enforced(job)):
        try:
            proofs = _job_proofs(hub, jid)
        except Refused as e:
            return [str(e)]
        held += [w for pr, h in heads.items() for w in (gate.check(job, pr, h, proofs) if gated else None,
                                                        qa.check(job, pr, h, proofs) if qa_gated else None) if w]
        held += [] if held else _proofs_held(job, jid, hub, {_pr_repo(pr): h for pr, h in heads.items()}, proofs)
    if held:
        return held
    for pr in to_start:
        rc, said = gh(["pr", "ready", pr])
        held.append("%s was a draft: CI started; run done again when it is green" % pr if rc == 0
                    else "cannot mark %s ready: %s" % (pr, _short(said)))
    if held:
        return held
    for pr, head, draft in to_merge:
        if draft:
            rc, said = gh(["pr", "ready", pr])
            if rc != 0:
                return ["cannot mark %s ready: %s" % (pr, _short(said))]
        why = _merge_at(gh, pr, head)
        if why and draft:  # never leave it ready: the repo's auto-merge would merge it at whatever head comes next
            rc, said = gh(["pr", "ready", pr, "--undo"])
            why += "; back to draft" if rc == 0 else "; cannot put it back to draft (%s)" % _short(said)
        if why:
            return [why]
    return []


def _qa_missing(job, pr, head, reason):
    """qa.check when he is required, with the reason unless it is only the job's lane."""
    why = qa.check(job, pr, head, None) if reason else None
    return "%s; he is required: %s" % (why, reason) if why and reason != qa.BY_LANE else why


def _infra_held(job, jid, hub, env, heads):
    """infra.merge_blocked against the other live work-lane jobs' Grafana use and this device's caps. The hub's
    Grafana sum (one row per work-lane job with an estimate) is read only once the local checks pass."""
    from opsctl import settings
    if job.get("lane") != "work" or not job.get("infra_estimate"):
        return None
    why = infra.local_blocked(job, heads)
    if why:
        return "infra: %s" % why
    try:
        usage = hub.grafana_usage(exclude=jid) or {}
    except HubError as e:
        return "cannot read the work lane's Grafana use from the hub: %s" % e
    why = infra.merge_blocked(job, {k: usage.get(k, 0) for k in infra.GRAFANA}, infra.caps(settings.load(env)), heads)
    return why and "infra: %s" % why


def _proofs_held(job, jid, hub, heads, proofs=None):
    """proof.missing for a job whose handoff has Proof: lines ([] for an older one); heads: {repo: head sha}, None for
    a local job; proofs: the job's proofs when already read. A hub before v3.78 (404) holds: proofs are never skipped
    silently."""
    if not proof.enforced(job):
        return []
    try:
        proofs = hub.proofs(jid) if proofs is None else proofs
    except HubError as e:
        if e.status == 404:
            return ["proof: the hub has no proof routes (hub before v3.78): update the hub, then try again"]
        return ["proof: cannot read the job's proofs from the hub: %s" % e]
    return ["proof: %s" % w for w in proof.missing(job, proofs, heads)]


def _short(said):
    return " ".join(str(said).split())[:200]


def _merge_at(gh, pr, head):
    """Merges pr pinned to head; None when it is merged, else why not."""
    rc, said = gh(["pr", "merge", pr, "--squash", "--match-head-commit", head])
    if rc != 0:
        return "the merge of %s failed: %s" % (pr, _short(said))
    try:
        merged = _pr_view(gh, pr)["merged"]
    except Refused as e:
        return str(e)
    return None if merged else "%s is not merged yet after the merge call" % pr


REPORT_MAX, NOTE_MAX, ITEM_TITLE_MAX = 10000, 2000, 120


def _finish(hub, jid, role, args, env, out):
    """A local-builder job ends done with its report: the report as progress (at most REPORT_MAX characters, in
    entries that fit the client's text cap) and its start as the done note. No PR."""
    reason = " ".join((args.reason or "").split())
    if args.not_achieved != bool(reason) or len(reason) > REASON_MAX:
        raise Refused("--not-achieved and --reason go together, the reason at most %d characters" % REASON_MAX)
    j = _find(hub, jid)
    if j is None:
        raise Refused("job %s not found in this device's lane" % jid)
    if j.get("agent") != "local-builder":
        raise Refused("only a local-builder job finishes with a report; this job ends with its PR (review, done)")
    path = os.path.abspath(args.report_file)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            report = f.read()
    except OSError as e:
        raise Refused("cannot read the report file: %s" % e)
    if not report.strip():
        raise Refused("the report file is empty")
    if j.get("state") == "done":
        out.write("job done (already done)\n")
        return 0
    if args.not_achieved:
        return _not_achieved(hub, jid, role, j, reason, report, path, env, out)
    why = gate.check(j, gate.LOCAL, None, _job_proofs(hub, jid)) if gate.mode(j) == "critical" else None
    if why:
        raise Refused("critical job: %s; a read-only verifier checks the results first" % why)
    held = _proofs_held(j, jid, hub, None)
    if held:
        raise Refused("proofs missing: %s (opsctl job proof run|add, then finish again)" % "; ".join(held))
    _post_report(hub, jid, report, path, env)
    return _complete_done(hub, jid, out, "report posted", note=report[:NOTE_MAX])


def _post_report(hub, jid, report, path, env):
    body = report[:REPORT_MAX]
    if len(report) > REPORT_MAX:
        body += "\n\n(report cut at %d characters; the full report is %s on %s)" % (REPORT_MAX, path,
                                                                                env.get("USER") or "this device")
    size = MAX_TEXT - 40
    parts = [body[i:i + size] for i in range(0, len(body), size)]
    for i, part in enumerate(parts, 1):
        hub.progress(jid, ("report (%d/%d):\n" % (i, len(parts)) if len(parts) > 1 else "report:\n") + part)


def _report_posted(j, since):
    """A whole report (its last part) was posted on the job at or after `since`."""
    for p in j.get("progress") or []:
        m = re.match(r"report(?: \((\d+)/(\d+)\))?:\n", p.get("text") or "")
        if m and m.group(1) == m.group(2) and p["at"] >= since:
            return True
    return False


NOT_ACHIEVED = "NOT ACHIEVED:"
HUB_CLOSED = "(closed: "  # the hub's own answer to a question still open when its run ended


def _not_achieved(hub, jid, role, j, reason, report, path, env, out):
    """Ends a local job whose steps could not run as failed, never as a pass, so no proof or critical gate applies:
    BigBossSteven approves the reason first. One approval ends one run (the hub's rule), so a retried job asks again.
    The report goes first, once per approval: the hub takes none after the end."""
    states = proof.item_states(j, _job_proofs(hub, jid))
    if states and all(result == "proven" for _, _, result in states):
        raise Refused("every step and Done-when item is proven: end with `opsctl job finish --report-file ...`")
    head = "%s %s" % (NOT_ACHIEVED, reason)
    text = "\n".join([head] + ["%s: %s (%s)" % (handoff_check.label(key), result, title[:ITEM_TITLE_MAX])
                               for key, title, result in states])
    asked = [q for q in j.get("questions") or [] if q.get("audience") == "steven" and q["text"].startswith(NOT_ACHIEVED)]
    if any(q.get("answer") is None for q in asked):
        out.write("BigBossSteven has not answered yet; end your turn now, you are resumed with the answer\n")
        return 0
    q = next((q for q in reversed(asked) if q["text"].split("\n")[0] == head), None)
    escalated = q is not None and q["answer"].startswith(ESCALATED_HEAD)
    if escalated and any(x.get("answer") is None and owner_path.owner_text(x) for x in j["questions"]):
        out.write("the owner has not answered yet; end your turn now, you are resumed with the answer\n")
        return 0
    if q is None or escalated or q["answer"].startswith(HUB_CLOSED):
        return _post_question(hub, jid, role, text, out, env)
    if not q["answer"].startswith("APPROVED"):
        raise Refused("BigBossSteven did not approve ending this job as not achieved: %s" % q["answer"])
    kept = _report_posted(j, q["answered_at"])
    if not kept:
        _post_report(hub, jid, "%s\n\n%s" % (text, report), path, env)
    try:
        hub.complete(jid, "not_achieved", note=reason, question_id=q["id"])
    except HubError as e:
        if e.status == 422:
            raise Refused("the hub does not take not_achieved (needs hub v3.102): update the hub; the job stays open")
        if isinstance(e.body, dict) and e.body.get("error") == "not_approved":
            return _post_question(hub, jid, role, text, out, env)
        raise
    out.write("job ended as not achieved (%s)\n" % ("the report posted earlier was kept" if kept else "report posted"))
    return 0


def _redact(text):
    return _SECRET.sub(lambda m: (m.group(1) or "") + "[redacted]", _TOKEN.sub("[redacted]", text))


def _cwd_repo():
    """owner/name of the cwd's origin, or None (not a GitHub clone)."""
    from opsctl import claude
    rc, url, _ = _git(os.getcwd(), "remote", "get-url", "origin", timeout=30)
    try:
        return claude.parse_repo(url) if rc == 0 and url else None
    except claude.RepoError:
        return None


def _cwd_head():
    rc, sha, _ = _git(os.getcwd(), "rev-parse", "HEAD", timeout=30)
    return sha if rc == 0 and gate.SHA.fullmatch(sha) else None


def _proof_fields(role, args):
    step, kind = args.step, args.kind
    if gate.reserved(step) or not proof.STEP.fullmatch(step):
        raise Refused("--step must be 1..999, done:1..done:999, simplicity or qa, not %r" % step[:60])
    if kind not in proof.KINDS:
        raise Refused("--kind must be one of %s" % ", ".join(proof.KINDS))
    if role == "qa-kevin" and (step, kind) != ("qa", "rerun"):
        raise Refused("QA Kevin records only his re-runs: --step qa --kind rerun")
    repo = args.repo
    if repo is not None:
        try:
            from opsctl import claude
            repo = claude.parse_repo(repo)
        except Exception as e:
            raise Refused("--repo: %s" % e)
    return {"step": step, "kind": kind, "repo": repo or _cwd_repo()}


def _after_merge_ready(hub, jid, step, args, env):
    """Refuses a proof of an after-merge item until every PR of the job is merged or dropped."""
    j = _find(hub, jid) or {}
    if step not in (j.get("after_merge") or []):
        return
    states = _pr_states(j, jid, args.gh, env)
    if not states:
        raise Refused("%s is proven after the merge, and the job has no PR yet" % step)
    waiting = ["%s (%s)" % (pr, st or "gh failed") for pr, st in states.items() if st not in ("MERGED", "DROPPED")]
    if waiting:
        raise Refused("%s is proven after the merge; not merged yet: %s" % (step, ", ".join(waiting)))


def _post_proof(hub, jid, p, out):
    try:
        hub.add_proof(jid, {k: v for k, v in p.items() if v is not None})
    except HubError as e:
        out.write("opsctl job: proof not recorded (hub said: %s)\n" % e)
        return False
    out.write("proof recorded: step %s %s exit=%s sha=%s\n" % (p["step"], p["kind"], p.get("exit_code"),
                                                              (p.get("sha") or "-")[:12]))
    return True


def _proof(hub, jid, role, args, env, out):
    return {"run": _proof_run, "add": _proof_add, "list": _proof_list, "check": _proof_check}[args.op](
        hub, jid, role, args, env, out)


def _proof_run(hub, jid, role, args, env, out):
    p = _proof_fields(role, args)
    cmd = args.cmd
    if not cmd:
        raise Refused("proof run needs the command after --")
    _after_merge_ready(hub, jid, p["step"], args, env)
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors="replace")
        rc, output = r.returncode, r.stdout or ""
    except OSError as e:
        rc, output = 127, "%s: %s\n" % (cmd[0], e)
    out.write(output)
    p.update(sha=_cwd_head(), command=_redact(shlex.join(cmd))[:proof.COMMAND_MAX], exit_code=rc,
             excerpt=_redact(output)[-proof.EXCERPT_MAX:] or None)
    if not _post_proof(hub, jid, p, out):
        return rc or 1
    return rc


def _proof_add(hub, jid, role, args, env, out):
    if role != "builder":
        raise Refused("%s may not add a proof by hand" % role)
    p = _proof_fields(role, args)
    if args.sha is not None and not gate.SHA.fullmatch(args.sha):
        raise Refused("--sha must be a full commit sha")
    if args.link is not None and (len(args.link) > proof.LINK_MAX or not re.match(r"(https?://|/)", args.link)):
        raise Refused("--link must be an http(s) URL or an absolute path of at most %d characters" % proof.LINK_MAX)
    if p["kind"] in ("test-red", "test-green", "lint", "typecheck") and not (args.command and args.excerpt_file):
        raise Refused("a %s proof added by hand needs --command and --excerpt-file (its run's output); "
                      "prefer `proof run`" % p["kind"])
    _after_merge_ready(hub, jid, p["step"], args, env)
    excerpt = None
    if args.excerpt_file:
        excerpt = _redact(_read_text(args.excerpt_file, "excerpt"))[-proof.EXCERPT_MAX:]
    p.update(sha=args.sha or _cwd_head(), command=args.command and _redact(args.command)[:proof.COMMAND_MAX],
             exit_code=args.exit_code, excerpt=excerpt, link=args.link)
    return 0 if _post_proof(hub, jid, p, out) else 1


def _proof_list(hub, jid, role, args, env, out):
    for p in hub.proofs(jid):
        out.write(json.dumps(p, sort_keys=True) + "\n")
    return 0


def _proof_check(hub, jid, role, args, env, out):
    """proof.missing at the heads of the job's PRs (before any PR: the cwd's HEAD; a local job: no sha). An open
    after-merge item is only listed until the PRs are merged, then missing."""
    j = _find(hub, jid)
    if j is None:
        raise Refused("job %s not found in this device's lane" % jid)
    if not proof.enforced(j) and not j.get("after_merge"):
        out.write("the job's handoff has no Proof: lines: the proof gate does not apply\n")
        return 0
    if j.get("agent") == "local-builder":
        heads = None
    else:
        prs = [u for u in (j.get("pr_urls") or [j.get("pr_url")]) if u]
        heads = {_pr_repo(pr): _pr_view(args.gh, pr)["head"] for pr in prs} or {_cwd_repo(): _cwd_head()}
    held = _proofs_held(j, jid, hub, heads)
    due = _after_merge_held(hub, jid, j)
    states = set(_pr_states(j, jid, args.gh, env).values()) if due else set()
    later = []
    if not states or states - {"MERGED", "DROPPED"}:
        later = due
    elif "MERGED" in states:
        held += ["proof: %s" % d for d in due]
    out.write("".join("after merge: %s\n" % d for d in later))
    out.write("".join("missing: %s\n" % h for h in held) or "every%s step, Done-when item and simplicity check is proven\n"
              % (" other" if later else ""))
    return 1 if held else 0


def _mode(hub, jid, role, args, env, out):
    if (_find(hub, jid) or {}).get("mode") == "critical":
        out.write("job %s is already critical; nothing to change\n" % jid)
        return 0
    hub.raise_mode(jid, args.mode, args.reason)
    out.write("mode raised to critical: follow the critical gate (reviewers, verifier, opsctl job review --review)\n")
    return 0


CONNECTION = re.compile(r"connection \S+: ")  # the hub ends such a HELPMEE by itself once the connection works


def _flag(hub, jid, role, args, env, out):
    if args.op == "set":
        if args.kind == "helpmee":
            _no_terminal_step(args.reason)
            if _handed(hub, jid, "connection" if CONNECTION.match(args.reason) else "helpmee", args.reason, env, out,
                       waits=False):
                return 0
        hub.set_flag(jid, args.kind, args.reason)
    else:
        hub.clear_flag(jid, args.kind)
    out.write("flag %s %s\n" % (args.kind, "set" if args.op == "set" else "cleared"))
    return 0


def _request(env, jid, role, note, kind=None, **extra):
    """The request file the listener acts on: $OPSCTL_STATE_DIR/requests/<job>.json."""
    sd = env.get("OPSCTL_STATE_DIR")
    if not sd:
        raise Refused("OPSCTL_STATE_DIR is unset")
    d = os.path.join(sd, "requests")
    os.makedirs(d, mode=0o700, exist_ok=True)
    tmp = os.path.join(d, ".%s.json" % jid)
    rq = {"job_id": jid, "note": note, "at": time.time(), "by": role}
    if kind:
        rq["kind"] = kind
    rq.update(extra)
    with open(tmp, "w") as f:
        json.dump(rq, f)
    os.replace(tmp, os.path.join(d, "%s.json" % jid))


def _queued(env, jid):
    """The job's request the listener has not taken yet, {} when there is none."""
    return _read_json(os.path.join(env.get("OPSCTL_STATE_DIR") or "", "requests", "%s.json" % jid))


def _refuse_queued_handback(env, jid, so):
    kind = _queued(env, jid).get("kind")
    if kind in ("qa-handback", "ci-handback", "qa-pass"):
        raise Refused("a %s is queued for this job: the listener resumes the Builder with it when a build slot is "
                      "free, %s" % (kind, so))


def _slot(env, jid):
    return ((state.load(env["OPSCTL_STATE_DIR"]).get("listener") or {}).get("slots") or {}).get(jid) or {}


def _parked_on(env, jid):
    """The job that `jid` is parked on, or asked to be parked on, on this device; else None."""
    rq = _queued(env, jid)
    if rq:
        return rq.get("until_job")
    slot = _slot(env, jid)
    return slot.get("parked_on") if slot.get("state") == "parked" else None


def _park(hub, jid, role, args, env, out):
    other, reason = args.until_job, " ".join(args.reason.split())
    if not reason or len(reason) > REASON_MAX:
        raise Refused("--reason says why this job waits, in 1 to %d characters" % REASON_MAX)
    if not _ID.match(other):
        raise Refused("--until-job %r is not a job id" % other)
    if other == jid:
        raise Refused("job %s cannot wait for itself" % jid)
    st = (_find(hub, jid) or {}).get("state")
    if st != "building":
        raise Refused("only a building job is parked; this one is %s" % (st or "unknown"))
    if _slot(env, jid).get("state") in (None, "queued"):
        raise Refused("no Builder of job %s was started on this device: nothing to park" % jid)
    try:
        waits_for = _find(hub, other)
    except HubError as e:
        raise Refused("job %s cannot be read in this lane: %s" % (other, e))
    if waits_for is None:
        raise Refused("job %s cannot be read in this lane: the hub does not know it" % other)
    if waits_for.get("state") in ENDED:
        raise Refused("job %s has already ended (%s): nothing to wait for" % (other, waits_for["state"]))
    _refuse_queued_handback(env, jid, "so it is not parked")
    seen, at = [], other
    while at and at not in seen:
        seen.append(at)
        at = _parked_on(env, at)
        if at == jid:
            raise Refused("job %s is itself parked on this job (%s): neither would ever start"
                          % (other, " -> ".join(seen + [jid])))
    _request(env, jid, role, reason, kind="park", until_job=other)
    text = "parked until job %s ends: %s" % (other, reason)
    try:
        hub.progress(jid, "%s: %s" % (role, text))
    except HubError as e:
        out.write("opsctl job: park logged locally only (hub said: %s)\n" % e)
    out.write("%s. The listener resumes the Builder then. %s\n" % (
        text, "Clear the flag and end your turn." if role == "devops" else "Push your work and end your turn now."))
    return 0


def _restart(hub, jid, role, args, env, out):
    try:
        approved = (hub.job(jid) or {}).get("state") == "approved"
    except HubError:
        approved = False
    if approved:
        out.write("job %s is approved, not claimed yet: nothing to restart; it starts when a build slot is free\n" % jid)
        return 0
    request_restart(hub, jid, role, args.note, env, out)
    return 0


def request_restart(hub, jid, role, note, env, out):
    _refuse_queued_handback(env, jid, "so no restart is needed")
    _request(env, jid, role, note[:2000])
    try:
        hub.progress(jid, "%s: restart requested%s" % (role, ": " + note if note else ""))
    except HubError as e:  # the request file is what the listener acts on
        out.write("opsctl job: restart logged locally only (hub said: %s)\n" % e)
    out.write("restart requested; the listener relaunches the Builder\n")


DEVOPS_BRANCH = re.compile(r"^devops/[a-z0-9][a-z0-9._-]{0,59}$")
FIX_CHECK_TIMEOUT = 1800


def _protected(path):
    """A file Devops may never change in a fix: env files, keys and certificates, Claude permission settings."""
    parts = path.lower().split("/")
    base = parts[-1]
    claude_dir = parts[parts.index(".claude") + 1:] if ".claude" in parts[:-1] else None
    return (base.startswith(".env") or base.endswith((".pem", ".key", ".p12", ".pfx"))
            or base.startswith(("id_rsa", "id_ed25519", "id_ecdsa")) or "secret" in base
            or (claude_dir is not None and (claude_dir[0].startswith("settings") or claude_dir[0] == "hooks")))


def _git(cwd, *args, timeout=300):
    # no replace refs or grafts: what is read is what a push sends
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE=os.devnull)
    try:
        p = subprocess.run(["git", "-C", cwd, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           env=env, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return 127, "", str(e)
    return p.returncode, (p.stdout or "").strip(), " ".join((p.stderr or "").split())[:300]


def _owners(env, hub, jid):
    """GitHub owners Devops may push to: the settings' logins and mapped owners, and the job's repos' owners."""
    from opsctl import claude
    out = set()
    try:
        from opsctl import settings
        gh = settings.load(env)["github"]
        out |= {gh["default"].lower()} if gh.get("default") else set()
        out |= {k.split("/", 1)[0].lower() for k in gh.get("accounts") or {}}
        out |= {v.lower() for v in (gh.get("accounts") or {}).values()}
    except Exception:
        pass
    j = _find(hub, jid) or {}
    try:
        out |= {r.split("/", 1)[0] for r in claude.job_repos(j, owner=_owner(env))}
    except claude.RepoError:
        pass
    return out


def _fix_remote(top, env, hub, jid):
    """origin's one GitHub repo (fetch, push and insteadOf rewrites agree), owned by the owner."""
    from opsctl import claude
    urls = (_git(top, "config", "--get-all", "remote.origin.url")[1] + "\n" +
            _git(top, "config", "--get-all", "remote.origin.pushurl")[1]).split()
    try:
        repos = {claude.parse_repo(u) for u in urls}
    except claude.RepoError:
        raise Refused("origin is not a GitHub repo")
    if len(repos) != 1:
        raise Refused("origin's fetch and push urls name different repos: %s" % ", ".join(sorted(repos)) or "none")
    if _git(top, "config", "--get-regexp", r"^url\..*\.pushinsteadof$")[0] == 0:
        raise Refused("a url.*.pushInsteadOf rewrite is set; the push target cannot be checked")
    repo = repos.pop()
    for line in _git(top, "config", "--get-regexp", r"^url\..*\.insteadof$")[1].splitlines():
        key, _, prefix = line.partition(" ")
        target = key[len("url."):-len(".insteadof")]
        for u in urls:
            if not u.startswith(prefix):
                continue
            try:
                if claude.parse_repo(target + u[len(prefix):]) != repo:
                    raise Refused("a url insteadOf rewrite sends %s elsewhere" % repo)
            except claude.RepoError:  # a local mirror path, not another GitHub repo
                if "://" in target or ":" in target.split("/", 1)[0]:
                    raise Refused("a url insteadOf rewrite sends %s to %s" % (repo, target))
    if repo.split("/", 1)[0] not in _owners(env, hub, jid):
        raise Refused("%s is not one of the owner's repos (accounts in the settings or this job)" % repo)
    return repo


def _fix_base(top):
    rc, ref, _ = _git(top, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    if rc == 0 and ref.startswith("origin/"):
        return ref[len("origin/"):]
    for b in ("main", "master"):
        if _git(top, "rev-parse", "--verify", "-q", "refs/remotes/origin/" + b)[0] == 0:
            return b
    raise Refused("cannot find origin's default branch")


def _fix_raw(top, branch, base, sha):
    """The `--raw` diff lines of every commit that would be pushed; no commits or a merge commit is refused."""
    span = "origin/%s..%s" % (base, sha)
    rc, n, err = _git(top, "rev-list", "--count", span)
    if rc != 0:
        raise Refused("cannot compare with origin/%s: %s" % (base, err))
    if n == "0":
        raise Refused("%s has no commits beyond origin/%s" % (branch, base))
    if _git(top, "rev-list", "--count", "--merges", span)[1] != "0":
        raise Refused("%s has merge commits: rebase the fix onto origin/%s first" % (branch, base))
    # every commit that would be pushed, renames split into delete + add, so a protected file cannot hide in the
    # history (added then removed), behind a rename, or as a symlink
    rc, raw, err = _git(top, "-c", "core.quotepath=false", "log", "--no-renames", "--ignore-submodules=none", "--raw",
                        "--no-abbrev", "--format=", span)
    if rc != 0:
        raise Refused("cannot read the commits: %s" % err)
    return raw


def _fix_scan(top, branch, base, sha):
    """Check every commit that would be pushed; returns the CI files it changes."""
    return _check_raw(_fix_raw(top, branch, base, sha))


def _check_raw(raw):
    """Refuse protected files and symlinks in `--raw` diff lines; returns the CI files they change."""
    bad, links, ci = [], [], []
    for line in raw.split("\n"):  # not splitlines(): a name may hold a unicode line break
        meta, _, path = line.partition("\t")
        if not path:
            continue
        if _protected(path) or path.startswith('"'):  # git still quotes names with tabs, newlines or quotes
            bad.append(path)
        if path.lower().startswith(".github/") or path == "scripts/verify.sh":
            ci.append(path)  # a fix may repair CI, but never merges a change to its own checks by itself
        if meta.split()[1:2] == ["120000"]:
            links.append(path)
    if bad:
        raise Refused("a devops fix never changes env, key, secret or permission files: %s"
                      % ", ".join(sorted(set(bad))))
    if links:
        raise Refused("a devops fix adds no symlinks: %s" % ", ".join(sorted(set(links))))
    return sorted(set(ci))


def _fix_checks(top, base, out):
    """The default branch's scripts/verify.sh on the fix, so the fix cannot loosen its own checks."""
    rc, script, _ = _git(top, "show", "origin/%s:scripts/verify.sh" % base)
    if rc != 0:
        out.write("opsctl job: origin/%s has no scripts/verify.sh; CI is the only check\n" % base)
        return
    scripts = os.path.join(top, "scripts")
    made_dir = not os.path.isdir(scripts)
    path = None
    short_tmp = tempfile.mkdtemp(prefix="opsctl-v-", dir="/tmp")
    try:
        os.makedirs(scripts, exist_ok=True)
        fd, path = tempfile.mkstemp(dir=scripts, prefix=".opsctl-verify-", suffix=".sh")
        with os.fdopen(fd, "w") as f:
            f.write(script)
        p = subprocess.run(["bash", path], cwd=top, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=FIX_CHECK_TIMEOUT, env=dict(os.environ, TMPDIR=short_tmp))
        ok, tail = p.returncode == 0, " ".join(((p.stdout or "") + (p.stderr or "")).split())[-300:]
    except (OSError, subprocess.SubprocessError) as e:
        ok, tail = False, str(e)
    finally:
        shutil.rmtree(short_tmp, ignore_errors=True)
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass
        if made_dir:
            try:
                os.rmdir(scripts)
            except OSError:
                pass
    if not ok:
        raise Refused("scripts/verify.sh (from origin/%s) failed, nothing pushed: %s" % (base, tail))


def _not_installed(top, env, cmd="fix-pr"):
    """Refuses the checkout a listener runs from: a devops/ branch left there stops its kit updates."""
    from opsctl import updater
    home = env.get("HOME") or os.path.expanduser("~")
    for unit in (updater.LISTENER, updater.INSTANCE_LISTENER):
        live = updater.live_controller(home, env, (unit,))
        if live and os.path.realpath(live) == os.path.realpath(top):
            raise Refused("nothing pushed: %s is the installed ops-controller checkout. Clone the repo under your "
                          "cwd, `git fetch %s <branch>:<branch>` into the clone, run %s there, then "
                          "`git -C %s switch <default branch>` to put this checkout back" % (top, top, cmd, top))


def _fix_pr(hub, jid, role, args, env, out):
    """Devops' only way to change one of the owner's repos: from devops/<topic>, checks green, a plain push (never
    force, never main), a PR and auto-merge (squash) so it lands once CI and the required checks pass. A fix that
    changes CI or the checks gets its PR without auto-merge: the owner merges it."""
    from opsctl import fastfix
    items = _claim_items(args.proof_file, what="a fix")
    top, branch = _checkout(args.dir)
    _not_installed(top, env)
    if not DEVOPS_BRANCH.match(branch):
        raise Refused("the checkout is on %r: a fix is pushed only from a branch devops/<short-topic>, never main"
                      % (branch or "a detached HEAD"))
    repo = _fix_remote(top, env, hub, jid)
    fastfix.refuse_fix_pr(hub, jid, repo, env)
    base, sha = _fetched(top, branch)
    ci = _fix_scan(top, branch, base, sha)
    try:
        _post_claim(hub, jid, "fix", "fix", items, sha=sha, repo=repo)
        on_pr = None
    except HubError as e:
        if e.status != 409:
            raise
        on_pr = "Proof: %s" % json.dumps(items, separators=(",", ":"))
    if not _checked_push(top, base, sha, branch, out, "-u"):
        return 1
    return _fix_open(hub, jid, args, repo, base, branch, ci, out, on_pr)


def _fast_fix(hub, jid, role, args, env, out):
    from opsctl import fastfix
    return fastfix.command(hub, jid, args, env, out)


REPO_NAME = re.compile(r"(?!\.)[A-Za-z0-9_.-]{1,100}")
_ABSENT = ("could not resolve", "not found")


def _repo_create(hub, jid, role, args, env, out):
    """A new empty repo under the lane's own GitHub account (`github.default`): private unless --public, refused when
    it exists. Never pushes; hub_repos (the owner's setting) is not touched."""
    from opsctl import accounts, claude, settings, workspace
    if not REPO_NAME.fullmatch(args.name):
        raise Refused("bad repo name %r: 1-100 of letters, digits, _ . -, not starting with a dot" % args.name[:100])
    conf = settings.load(env)
    owner = conf["github"].get("default")
    if not owner:
        raise Refused("github.default is not set in the settings: no account to create the repo under")
    full = "%s/%s" % (owner, args.name)
    try:
        job_repo = claude.parse_repo((_find(hub, jid) or {}).get("repo"), owner=owner)
    except claude.RepoError:
        job_repo = None
    if job_repo and accounts.account_for(conf["github"], full) != accounts.account_for(conf["github"], job_repo):
        raise Refused("%s belongs to another GitHub account than this job's repo %s: the job's token cannot create it"
                      % (full, job_repo))
    url, vis = "https://github.com/" + full, "public" if args.public else "private"
    asked = "(%s, requested %s)" % (url, vis)
    rc, said = args.gh(["repo", "view", full, "--json", "name"])
    if rc == 0:
        hub.progress(jid, "repo-create: refused, %s already exists %s" % (full, asked))
        raise Refused("%s already exists: agents never change an existing repo" % full)
    if not any(m in said.lower() for m in _ABSENT):
        hub.progress(jid, "repo-create: failed, could not tell whether %s exists, nothing created %s: %s"
                     % (full, asked, _short(said)))
        raise Refused("could not tell whether %s exists, nothing created: %s" % (full, _short(said)))
    cmd = ["repo", "create", full, "--public" if args.public else "--private"]
    if args.description:
        cmd += ["--description", args.description]
    if args.readme:
        cmd.append("--add-readme")
    rc, said = args.gh(cmd)
    if rc != 0:
        hub.progress(jid, "repo-create: failed to create %s %s: %s" % (full, asked, _short(said)))
        out.write("opsctl job: repo-create failed: %s\n" % " ".join(said.split())[:300])
        return 1
    notes = ["created %s (%s)" % (url, vis)]
    if args.clone:
        root = workspace.work_root(env, conf)
        dest = os.path.join(root, args.name)
        if os.path.exists(dest):
            notes.append("created but not cloned: %s already exists" % dest)
        else:
            rc, _, err = _git(".", "clone", "-q", url, dest)  # git makes the work root too
            if rc == 0:
                rc, _, err = _git(dest, "config", "opsctl.managed", "true")
                notes.append("cloned to %s" % dest + ("" if rc == 0 else " but not marked opsctl.managed: %s" % err))
            else:
                notes.append("created but not cloned: %s" % err)
    if conf.get("lane") == "hub":
        notes.append("%s is not in hub_repos, the owner's setting, which is not changed automatically: the owner "
                     "adds it on the hub before hub-lane jobs can use it" % full)
    text = "; ".join(notes)
    out.write(text + "\n")  # before the hub call: the URL must show even when logging fails
    hub.progress(jid, "repo-create: " + text)
    return 0


def _checkout(d):
    """(top, branch) of the checkout at d; branch is "" on a detached HEAD."""
    d = os.path.abspath(d)
    rc, top, err = _git(d, "rev-parse", "--show-toplevel")
    if rc != 0:
        raise Refused("%s is not a git checkout (%s)" % (d, err))
    rc, branch, _ = _git(top, "symbolic-ref", "-q", "--short", "HEAD")
    return top, branch if rc == 0 else ""


def _fetched(top, branch):
    """Fetch origin; (default branch, HEAD sha) of a clean checkout. What is checked is what is pushed."""
    rc, _, err = _git(top, "fetch", "-q", "origin")
    if rc != 0:
        raise Refused("git fetch origin failed, nothing pushed: %s" % err)
    base = _fix_base(top)
    if _git(top, "status", "--porcelain")[1]:
        raise Refused("the checkout has uncommitted changes: commit the fix on %s first" % branch)
    return base, _git(top, "rev-parse", "HEAD")[1]


def _checked_push(top, base, sha, branch, out, *flags):
    """The default branch's checks on sha, then a plain push of sha to branch (never forced, hooks on)."""
    _fix_checks(top, base, out)
    if _git(top, "rev-parse", "HEAD")[1] != sha or _git(top, "status", "--porcelain")[1]:
        raise Refused("the checks changed the checkout (new commits or files); nothing pushed")
    rc, _, err = _git(top, "push", "-q", *flags, "origin", "%s:refs/heads/%s" % (sha, branch))
    if rc != 0:
        out.write("opsctl job: push of %s failed (never forced): %s\n" % (branch, err))
        return False
    return True


def _fix_open(hub, jid, args, repo, base, branch, ci, out, proof_comment=None):
    """The fix's PR (an open one is reused), auto-merge unless it changes CI, and a progress entry. proof_comment:
    the fix's proof, commented on the PR when the hub took no proof record (a job not building or in review)."""
    from opsctl.agents import PR_URL
    rc, pr = args.gh(["pr", "list", "-R", repo, "--head", branch, "--state", "open", "--json", "url", "-q",
                      ".[0].url"])
    pr = pr.strip()
    if rc != 0 or not PR_URL.fullmatch(pr):
        body = (args.body + "\n\n" if args.body else "") + "Opened by Devops (opsctl) for hub job %s." % jid
        rc, said = args.gh(["pr", "create", "-R", repo, "--base", base, "--head", branch, "--title", args.title,
                            "--body", body])
        pr = said.strip().splitlines()[-1] if said.strip() else ""
        if rc != 0 or not PR_URL.fullmatch(pr):
            out.write("opsctl job: the PR was not opened: %s\n" % " ".join(said.split())[:300])
            return 1
    if proof_comment:
        rc, said = args.gh(["pr", "comment", pr, "--body", proof_comment])
        if rc != 0:
            out.write("opsctl job: the fix's proof was not commented on %s: %s\n" % (pr, " ".join(said.split())[:300]))
    if ci:
        rc, state = 0, "it changes CI or the checks (%s): auto-merge left off, the owner reviews and merges it" % (
            ", ".join(ci))
    else:
        rc, _ = args.gh(["pr", "merge", "-R", repo, pr, "--auto", "--squash"])
        state = "auto-merge on" if rc == 0 else "auto-merge NOT on"
    note = "devops: fix PR %s for %s (%s)" % (pr, repo, state)
    try:
        hub.progress(jid, note)
    except HubError as e:
        out.write("opsctl job: progress not posted (hub said: %s)\n" % e)
    out.write(note + "\n")
    return 0 if rc == 0 else 1


def _ci_scan(top, branch, base, sha):
    """Every commit a ci-push would add to origin/<branch>: plain commits as in fix-pr, merges only of the default
    branch, and a merge's hand edits (what differs from git's own merge) checked like any commit."""
    span = "origin/%s..%s" % (branch, sha)
    rc, n, err = _git(top, "rev-list", "--count", span)
    if rc != 0:
        raise Refused("cannot compare with origin/%s: %s" % (branch, err))
    if n == "0":
        raise Refused("%s has nothing beyond origin/%s: commit the fix first" % (branch, branch))
    own = [span, "^origin/%s" % base]  # the default branch's own commits come in with a merge and are not judged
    rc, raw, err = _git(top, "-c", "core.quotepath=false", "log", "--no-merges", "--no-renames", "--raw", "--format=",
                        *own)
    if rc != 0:
        raise Refused("cannot read the commits: %s" % err)
    lines = raw.split("\n")
    for m in _git(top, "rev-list", "--merges", *own)[1].split():
        parents = _git(top, "rev-list", "--parents", "-n", "1", m)[1].split()[1:]
        for p in parents[1:]:
            if _git(top, "merge-base", "--is-ancestor", p, "origin/%s" % base)[0] != 0:
                raise Refused("merge %s brings in commits that are not on origin/%s; only the default branch may be "
                              "merged into a PR branch" % (m[:7], base))
        auto = _git(top, "merge-tree", "--write-tree", *parents)[1].split("\n", 1)[0].strip()
        if not re.fullmatch(r"[0-9a-f]{40,64}", auto):
            raise Refused("cannot recompute merge %s" % m[:7])
        rc, hand, err = _git(top, "-c", "core.quotepath=false", "diff", "--no-renames", "--raw", auto, m)
        if rc != 0:
            raise Refused("cannot read merge %s: %s" % (m[:7], err))
        lines += hand.split("\n")
    ci = _check_raw("\n".join(lines))
    if ci:
        raise Refused("a CI fix on the PR branch never changes CI or the checks (%s): use fix-pr, the owner merges "
                      "that" % ", ".join(ci))


def _ci_push(hub, jid, role, args, env, out):
    """Devops' fix for a red check on one of the job's PRs (the one on the checkout's repo): from the job's branch
    (never main or any other), the default branch's scripts/verify.sh green, a plain push (never forced, hooks on),
    and a progress entry."""
    items = _claim_items(args.proof_file, what="a CI fix")
    j = _find(hub, jid)
    if j is None or j.get("state") != "review":
        raise Refused("job %s has no open PR (state %s)" % (jid, (j or {}).get("state") or "unknown"))
    from opsctl import claude
    from opsctl.agents import job_prs
    want = j.get("branch") or "ops/%s" % jid
    _valid("branch", want)
    try:
        prs = job_prs(j, claude.job_repos(j, owner=_owner(env)))
    except claude.RepoError as e:
        raise Refused("the job's repos: %s" % e)
    if not prs:
        raise Refused("job %s has no valid PR on its repos" % jid)
    top, branch = _checkout(args.dir)
    if branch != want:
        raise Refused("the checkout is on %r: a CI fix is pushed only from the job's branch %s"
                      % (branch or "a detached HEAD", want))
    repo = _fix_remote(top, env, hub, jid)
    mine = [p for p in prs if _pr_repo(p) == repo]
    if not mine:
        raise Refused("the checkout is %s, but the job's PRs are on %s"
                      % (repo, ", ".join(sorted({_pr_repo(p) for p in prs}))))
    heads = []
    for pr in mine:
        rc, head = args.gh(["pr", "view", pr, "--json", "headRefName", "-q", ".headRefName"])
        if rc == 0 and head.strip() == want:
            break
        heads.append(head.strip()[:100] if rc == 0 else "gh failed")
    else:
        raise Refused("the PR's head branch (%s) is not the job's branch %s" % (", ".join(heads), want))
    base, sha = _fetched(top, branch)
    if branch in (base, "main", "master"):
        raise Refused("never on the default branch")
    if _git(top, "rev-parse", "--verify", "-q", "refs/remotes/origin/%s" % branch)[0] != 0:
        raise Refused("origin has no branch %s: the PR's branch is gone" % branch)
    if _git(top, "merge-base", "--is-ancestor", "origin/%s" % branch, sha)[0] != 0:
        raise Refused("origin/%s has commits this checkout lacks (the listener may have updated the branch): pull "
                      "first (git merge origin/%s), never force" % (branch, branch))
    _ci_scan(top, branch, base, sha)
    _post_claim(hub, jid, "fix", "fix", items, sha=sha, repo=repo, link=pr)
    if not _checked_push(top, base, sha, branch, out):
        return 1
    note = "devops: pushed CI fix %s to %s for %s" % (sha[:7], branch, pr)
    try:
        hub.progress(jid, note)
    except HubError as e:
        out.write("opsctl job: progress not posted (hub said: %s)\n" % e)
    out.write(note + "\n")
    return 0


def _handback(hub, jid, role, args, env, out):
    """Devops found the red check is the job's own code: the listener resumes the Builder on its branch with it."""
    if not args.note.strip():
        raise Refused("handback needs the failing check output in --note")
    if _is_local(hub, jid):
        raise Refused("job %s is a local job: no PR, no CI, nothing to hand back (use restart)" % jid)
    if env.get("OPSCTL_STATE_DIR") and os.path.exists(os.path.join(env["OPSCTL_STATE_DIR"], "requests",
                                                                   "%s.json" % jid)):
        raise Refused("a restart request for job %s is pending; wait for the listener to act on it" % jid)
    _request(env, jid, role, args.note[:4000], kind="ci-handback")
    try:
        hub.progress(jid, "devops: the failing CI check is in the job's own code; handed back to the Builder")
    except HubError as e:
        out.write("opsctl job: hand-back logged locally only (hub said: %s)\n" % e)
    out.write("handed back; the listener resumes the Builder on its branch\n")
    return 0


def _audit(hub, jid, env):
    """(auditor, target): from the job and the session env the listener set, never from a flag, so a session
    cannot file for another auditor or target. A self-test session (OPSCTL_SELFTEST_DIR) has no job: the
    auditor is OPSCTL_SELFTEST_AUDITOR."""
    target = env.get("OPSCTL_AUDIT_TARGET")
    if not target:
        raise Refused("no OPSCTL_AUDIT_TARGET: only an audit session the listener started may do this")
    if env.get("OPSCTL_SELFTEST_DIR"):
        return env.get("OPSCTL_SELFTEST_AUDITOR") or "", target
    auditor = (_find(hub, jid) or {}).get("auditor")
    if not auditor:
        raise Refused("job %s is not an audit job" % jid)
    return auditor, target


def _selftest_log(env, name, record):
    """Appends one JSON line to $OPSCTL_SELFTEST_DIR/<name>; returns the line count."""
    path = os.path.join(env["OPSCTL_SELFTEST_DIR"], name)
    with open(path, "a") as f:
        f.write(json.dumps(record) + "\n")
    with open(path) as f:
        return sum(1 for _ in f)


def _finding(hub, jid, role, args, env, out):
    items = _claim_items(args.proof_file, what="a finding")
    if args.baseline is not None and not any(i["kind"] == "metric" for i in items):
        raise Refused("--baseline needs a metric item in the --proof-file (name, before: the value from the stats)")
    auditor, target = _audit(hub, jid, env)
    body = {"auditor": auditor, "target": target, "kind": args.kind, "fingerprint": args.fingerprint,
            "summary": args.summary, "proof": items}
    if args.metric:
        body["metric"] = {k: v for k, v in (("name", args.metric), ("agent", args.metric_agent),
                                            ("repo", args.metric_repo)) if v}
    if args.baseline is not None:
        body["baseline"] = args.baseline
    if env.get("OPSCTL_SELFTEST_DIR"):
        n = _selftest_log(env, "findings.jsonl", body)
        out.write("finding selftest-%d filed\n" % n)
        return 0
    status, f = hub.post_finding(body)
    if status == 409:
        out.write("duplicate: skipped\n")
    else:
        out.write("finding %s %s\n" % ((f or {}).get("id"), "filed" if status == 201 else "exists (open)"))
    return 0


def _followup_repo(hub, jid, args, env):
    """The repo to file on: one of the job's, or on the hub lane one of the hub_repos setting; --pr likewise."""
    from opsctl import claude
    job = _find(hub, jid)
    if job is None:
        raise Refused("job %s not found in this device's lane" % jid)
    named = _related([args.repo], env) if args.repo else []
    asked = set(named)
    if args.pr:
        asked.add(_pr_repo(_valid("pr_url", args.pr)))
    try:
        repos = claude.job_repos(job, owner=_owner(env))
        if job.get("lane") == "hub" and asked - set(repos):
            repos += [claude.parse_repo(r, owner=_owner(env)) for r in hub.get_settings().get("hub_repos") or []]
    except claude.RepoError as e:
        raise Refused("the repos of the job or the hub lane: %s" % e)
    foreign = sorted(asked - set(repos))
    if foreign:
        raise Refused("not on the repos this job may use (%s): %s" % (", ".join(repos), ", ".join(foreign)))
    return (named or repos)[0]


def _own_hosts(env):
    """The host names that must never be published: this device, the hub and the planner."""
    from opsctl import attachments, config, instance, settings
    try:
        conf = settings.load(env)
    except settings.SettingsError as e:
        raise Refused("cannot tell which host names to keep private: %s" % e)
    hub_url = config.hub_url(instance.hub_env(env))
    if not hub_url:
        raise Refused("cannot tell which host names to keep private: no https hub url in OPS_HUB_URL or the ops-hub config")
    urls = (hub_url, attachments.planner_url(env, conf))
    hosts = {urlsplit(u).hostname for u in urls if u} | {socket.gethostname().split(".")[0]}
    return sorted(hosts - {None, "", "localhost", "127.0.0.1"})


def _followup(hub, jid, role, args, env, out):
    if not followup.FINGERPRINT.fullmatch(args.fingerprint):
        raise Refused("--fingerprint must be 1 to 200 of A-Za-z0-9 . _ : / # @ + -: %r" % args.fingerprint[:80])
    f = {k: getattr(args, k).strip() for k in ("kind", "fingerprint", "title", "at", "problem", "fix")}
    empty = [k for k, v in f.items() if not v]
    if empty:
        raise Refused("empty --%s" % ", --".join(empty))
    if not proof.is_ref(f["at"]) or f["at"].startswith(("/", "~")):
        raise Refused("--at must be path:line inside the repo: %r" % f["at"][:80])
    f["proof"] = proof.parse_claim_proof(args.proof_file)
    try:
        f, changed = followup.clean(f, _redact, _own_hosts(env), env.get("HOME") or os.path.expanduser("~"))
    except ValueError as e:
        raise Refused(str(e))
    if changed:
        out.write("changed to keep private data out: %s\n" % ", ".join(changed))
    if env.get("OPSCTL_SELFTEST_DIR"):
        out.write("followup selftest-%d filed\n" % _selftest_log(env, "followups.jsonl", f))
        return 0
    repo = _followup_repo(hub, jid, args, env)
    same_repo_pr = args.pr and _pr_repo(args.pr) == repo
    source = "Hub job `%s`%s." % (jid, ", " + args.pr if same_repo_pr else "")
    text = followup.body(f, source)
    try:
        url, made, private = followup.publish(args.gh, repo, f, text)
    except followup.NotFiled as e:
        _post_chunks(hub, jid, "follow-up not filed on GitHub", "%s\n%s\n%s" % (e, f["title"], text))
        out.write("not filed on GitHub: %s; recorded on the hub job\n" % e)
        line = "1 finding recorded on the hub job"
    else:
        out.write("%s%s: %s\n" % ("filed" if made else "exists",
                                  " (private: keep this link out of PRs, commits and comments)" if private else "", url))
        line = "1 security finding filed privately" if f["kind"] == "security" else "%s: %s" % (f["title"], url)
        if made:
            hub.progress(jid, "follow-up filed: %s (%s)" % (url, f["fingerprint"]))
    out.write("Line for the PR's follow-up list:\n- %s\n" % line)
    return 0


def _spawn_fix(hub, jid, role, args, env, out):
    if not _ID.match(args.finding):
        raise Refused("bad finding id: %r" % args.finding)
    handoff = _read_text(args.handoff_file, "handoff")
    _check_handoff(handoff, "spawn-fix")
    after_merge = handoff_check.after_merge(handoff)
    if after_merge:
        raise Refused("a fix job is proven before its merge: remove '%s' from %s" % (handoff_check.MARK, ", ".join(after_merge)))
    selftest = bool(env.get("OPSCTL_SELFTEST_DIR"))
    job = {"repo": SELFTEST_REPO, "auditor": env.get("OPSCTL_SELFTEST_AUDITOR")} if selftest else _find(hub, jid) or {}
    if job.get("auditor") == "hub-improver":
        raise Refused("the hub-improver never spawns fixes: send its recommendations with propose-project")
    if job.get("auditor") == "agent-improver" and not args.owner_approval:
        raise Refused("the agent-improver sends every fix for the owner's approval: add --owner-approval")
    repo = _related([args.repo], env)[0] if args.repo else job.get("repo")
    body = {"repo": repo, "title": args.title, "prompt": args.brief or args.title, "handoff": handoff,
            "brief": args.brief or args.title, "agent": args.agent, "tier": args.tier, "mode": args.mode}
    if args.related:
        body["related_repos"] = _related(args.related, env)
    if args.owner_approval:
        body["approval"] = "owner"
    if selftest:
        try:
            got = hub.spawn_fix("selftest", body, dry_run=True) or {}
        except HubError as e:
            _selftest_log(env, "fixes.jsonl", {"ok": False, "error": "%s %s" % (e.status, e)})
            raise
        _selftest_log(env, "fixes.jsonl", {"ok": True, "job": got.get("job")})
        out.write("fix validated (self-test dry run, no job started); go on with the target\n")
        return 0
    try:
        job = (hub.spawn_fix(args.finding, body) or {}).get("job") or {}
    except HubError as e:
        if e.status == 409 and "finding_unproven" in json.dumps(e.body):
            raise Refused("finding %s is unproven: file it again with `opsctl job finding --proof-file`, then "
                          "spawn the fix" % args.finding)
        if not (args.owner_approval and e.status == 422 and "approval" in json.dumps(e.body)):
            raise
        out.write("opsctl job: hub too old for --owner-approval (needs hub v3.61); nothing sent\n")
        return 1
    if args.owner_approval:
        out.write("handoff sent for owner approval: %s\n" % job.get("id"))
    else:
        out.write("fix job %s started (approved); go on with the target\n" % job.get("id"))
    return 0


def _fingerprint(args):
    v = args.fingerprint.lower()
    if not _FINGERPRINT.match(v):
        raise Refused("--fingerprint must be a slug of a-z, 0-9, '.', '_', '-' (at most 200): %r" % args.fingerprint)
    return v


def _too_old(out, e, cmd, version, then):
    """Exit 1 for a route this hub does not have yet (404); any other error goes on."""
    if e.status != 404:
        raise e
    out.write("opsctl job: hub too old for %s (needs hub %s); %s\n" % (cmd, version, then))
    return 1


def _kit_fault(hub, jid, role, args, env, out):
    fingerprint = _fingerprint(args)
    body = {"repo": _related([args.repo], env)[0], "fingerprint": fingerprint, "title": args.title,
            "evidence": _TOKEN.sub("[cut]", _read_text(args.evidence_file, "evidence"))[:20000],
            "fix_wanted": args.fix, "source_job_id": jid}
    if args.related:
        body["related_repos"] = _related(args.related, env)
    try:
        r = hub.kit_fault(body)
    except HubError as e:
        return _too_old(out, e, "kit-fault", "v3.53", "nothing filed")
    kind = "sighting" if r["sighting"] else "filed"
    out.write("%s: %s\n" % (kind, r["job"]["id"]))
    hub.progress(jid, "kit fault %s: hub job %s (%s)" % (kind, r["job"]["id"], fingerprint))
    return 0


def _check(env):
    """(id, token) of the check the listener claimed for this run."""
    cid, token = env.get("OPSCTL_CHECK_ID"), env.get("OPSCTL_CHECK_TOKEN")
    if not cid or not token:
        raise Refused("no check was claimed for this run (OPSCTL_CHECK_ID and OPSCTL_CHECK_TOKEN unset)")
    return cid, token


def _check_item(i, it):
    if not isinstance(it, dict):
        raise Refused("--items-file: item %d must be an object" % i)
    proofs = it.get("proof", [])
    if not isinstance(proofs, list):
        raise Refused("--items-file: item %d: proof must be a list: %s" % (i, PROOF_HELP))
    try:
        proofs = [proof.claim_item(n, p) for n, p in enumerate(proofs, 1)]
    except Refused as e:
        raise Refused("--items-file: item %d: proof %s" % (i, e))
    out = {k: _redact(v) if isinstance(v, str) else v for k, v in it.items() if k != "proof"}
    return dict(out, proof=_redact_items(proofs)) if proofs else out


def _ready(env):
    """confirmed needs the listener's word that nothing was left to wait for: OPSCTL_CHECK_NOT_READY is []."""
    try:
        waits = json.loads(env.get("OPSCTL_CHECK_NOT_READY", ""))
    except ValueError:
        waits = None
    if waits == []:
        return
    why = (data_block("not-ready", "\n".join(map(str, waits))) if isinstance(waits, list)
           else "OPSCTL_CHECK_NOT_READY is missing or not a JSON list")
    raise Refused("confirmed needs a job that was ready to test; record cannot_verify with the reason:\n%s" % why)


def _check_result(hub, jid, role, args, env, out):
    cid, token = _check(env)
    if args.outcome == "confirmed":
        _ready(env)
    try:
        items = json.loads(_read_text(args.items_file, "items"))
    except ValueError as e:
        raise Refused("--items-file is not JSON: %s" % e)
    if not isinstance(items, list):
        raise Refused("--items-file must be a JSON list of items")
    body = {"token": token, "outcome": args.outcome, "versions": json.loads(env["OPSCTL_CHECK_VERSIONS"]),
            "items": [_check_item(i, it) for i, it in enumerate(items, 1)], "cleaned_up": args.cleaned_up == "yes"}
    if args.reason:
        body["reason"] = _redact(args.reason)
    c = hub.settle_check(cid, body)
    out.write("check recorded: %s; end your turn\n" % c["outcome"])
    return 0


def _check_fix(hub, jid, role, args, env, out):
    cid, token = _check(env)
    fingerprint = _fingerprint(args)
    body = {"token": token, "fingerprint": fingerprint, "title": _redact(args.title),
            "evidence": _redact(_read_text(args.evidence_file, "evidence"))[:20000],
            "fix_wanted": _redact(_read_text(args.fix_file, "fix")), "repo": _related([args.repo], env)[0]}
    if args.related:
        body["related_repos"] = _related(args.related, env)
    if args.existing_job:
        body["existing_job_id"] = args.existing_job
    r = hub.fix_check(cid, body)
    if r.get("todo"):
        out.write("no more fix rounds for this job: the owner decides (to-do %s); the outcome is waits_owner\n"
                  % r["todo"]["id"])
    else:
        out.write("%s: %s; the outcome is problems\n" % ("linked to the open job" if r["linked"] else "fix job sent",
                                                        r["job"]["id"]))
    return 0


def _check_site(hub, jid, role, args, env, out):
    try:
        if args.op == "stop":
            checksite.stop(jid, env, env["OPSCTL_STATE_DIR"])
            out.write("website copy removed\n")
            return 0
        url = checksite.start(jid, env, env["OPSCTL_STATE_DIR"])
    except checksite.SiteError as e:
        out.write("opsctl job: no website copy: %s. Record what needs it as a `skip` item with this error\n" % e)
        return 1
    out.write("copy of the live build: %s (signed in as %s, empty database, mock hub). Its items have `where` copy. "
              "Remove it with `opsctl job check-site stop`\n" % (url, checksite.USER))
    return 0


SITE_ACTIONS = (
    (re.compile(r"\bplanner-token\s+set\b"), "credential --name planner-access"),
    (re.compile(r"\bopsctl\s+connections\s+key\b"), "credential --name <connection>"),
    (re.compile(r"\bgit\b[^\n]*\spush\b[^\n]*\s(--force|-[a-z]*f\b|\+\S)|"
                r"\bforce[- ]push\s+(the|this|your|it|branch|origin|ops/)", re.I), "branch-repair --repo <owner/name> --to <sha>"),
)


def _no_terminal_step(text):
    """Refuses text that sends the owner to a terminal for what he does on the site."""
    for command, action in SITE_ACTIONS:
        if command.search(text.replace("\\\n", " ")):
            raise Refused("the owner does this on the site, not in a terminal; nothing was sent. Use "
                          '`opsctl job owner-action %s --why "<why>"`' % action)


def _no_secret(text, name):
    if _redact(text) != text:
        raise Refused("the %s look like they hold a secret; nothing was sent. Say where the owner finds the value, "
                      "never the value, and write no `key:` or `password=` in front of other text" % name)


def _owner_action(hub, jid, role, args, env, out):
    why, flag = " ".join(args.why.split()), "--reason" if args.op == "ref-delete" else "--why"
    if not why or len(why) > REASON_MAX:
        raise Refused("%s tells the owner why, in 1 to %d characters" % (flag, REASON_MAX))
    _no_secret(why, "words of " + flag)
    ask = {"branch-repair": _ask_branch_repair, "ref-delete": _ask_ref_delete, "credential": _ask_credential}[args.op]
    return ask(hub, jid, args, why, env, out)


def _job_repo(hub, jid, name):
    j = _find(hub, jid) or {}
    repos = [r for r in [j.get("repo")] + list(j.get("related_repos") or []) if r]
    repo = next((r for r in repos if r.lower() == name.lower()), None)
    if not repo:
        raise Refused("%s is not a repo of this job (%s)" % (name, ", ".join(repos)))
    return repo


def _ask_ref_delete(hub, jid, args, why, env, out):
    if not re.fullmatch(r"[0-9a-f]{40}", args.commit):
        raise Refused("--commit %r is not a full commit sha" % args.commit)
    repo = _job_repo(hub, jid, args.repo)
    try:
        with branch_repair.clone(repo, dict(env)) as c:
            body = ref_delete.ask(c, args.ref, args.commit)
    except branch_repair.ERRORS as e:
        raise Refused(str(e))
    if _handed(hub, jid, "ref-delete", "Delete %s of %s at %s: %s" % (args.ref, repo, args.commit[:12], why), env, out,
               dict(body, repo=repo, why=why), waits=False):
        return 0
    try:
        hub.ask_branch_repair(jid, dict(body, repo=repo, why=why))
    except HubError as e:
        return _too_old(out, e, "owner-action ref-delete", "v3.111", "nothing asked")
    out.write("the owner is asked to delete %s at %s (%d other ref(s) still hold the commit): end your turn, the job goes on "
              "once he answers\n" % (args.ref, args.commit[:12], body["others_total"]))
    return 0


def _ask_branch_repair(hub, jid, args, why, env, out):
    if not re.fullmatch(r"[0-9a-fA-F]{7,40}", args.to):
        raise Refused("--to %r is not a commit sha" % args.to)
    repo = _job_repo(hub, jid, args.repo)
    try:
        with branch_repair.clone(repo, dict(env)) as c:
            tip, target, commits = branch_repair.plan(c, branch_repair.branch_of(jid), args.to)
    except branch_repair.ERRORS as e:
        raise Refused(str(e))
    body = {"repo": repo, "tip": tip, "target": target, "commits": commits, "why": why}
    if _handed(hub, jid, "branch-repair", "Move the job's branch of %s from %s back to %s (%d commit(s) go): %s"
               % (repo, tip[:12], target[:12], len(commits), why), env, out, body, waits=False):
        return 0
    try:
        hub.ask_branch_repair(jid, body)
    except HubError as e:
        return _too_old(out, e, "owner-action branch-repair", "v3.110", "nothing asked")
    out.write("the owner is asked to move the branch from %s back to %s (%d commit(s) go): end your turn, the job goes on "
              "once he answers\n" % (tip[:12], target[:12], len(commits)))
    return 0


def _ask_credential(hub, jid, args, why, env, out):
    credential.store_for(env, args.name)
    head = "connection %s: " % args.name
    reason = "%s%s. Add it on the site's Connections page." % (head, why.rstrip("."))
    if _handed(hub, jid, "connection", reason, env, out, waits=False):
        return 0
    j = hub.set_flag(jid, "helpmee", reason)
    if not any(f["kind"] == "helpmee" and not f.get("cleared_at") and f["reason"].startswith(head) for f in j.get("flags") or []):
        out.write("opsctl job: this job already asks the owner something else, so nothing was asked; ask again once that "
                  "is answered\n")
        return 1
    out.write("the owner is asked for %s: end your turn, the job goes on once it works\n" % args.name)
    return 0


def _owner_step(hub, jid, role, args, env, out):
    body = {"title": args.title, "steps": _read_text(args.steps_file, "steps"), "blocks": args.blocks}
    for name, text in body.items():
        _no_secret(text, name)
        _no_terminal_step(text)
    slug = re.sub(r"[^a-z0-9]+", "-", args.title.lower()).strip("-")
    if not slug:
        raise Refused("--title needs letters or digits: %r" % args.title)
    body["fingerprint"] = slug[:200]
    if owner_path.hand_over(hub, _find(hub, jid), "owner-step", "%s\n\n%s\n\nBlocks: %s" % (args.title, body["steps"], args.blocks),
                            env, body, waits=False):
        out.write(owner_path.HANDED + "; go on with your work\n")
        return 0
    try:
        t = hub.add_owner_todo(jid, body)
    except HubError as e:
        return _too_old(out, e, "owner-step", "v3.97", "nothing recorded. Put the steps in `opsctl job progress` instead")
    out.write("owner to-do %s: %s\n" % (t["state"], t["id"]))
    return 0


def _propose_project(hub, jid, role, args, env, out):
    if env.get("OPSCTL_AUDIT_TARGET") != "system":
        raise Refused("only a hub-improver audit session (target `system`) proposes a project")
    proposal = _read_text(args.proposal_file, "proposal")
    for section in re.split(r"(?m)^(?=## )", proposal)[1:]:
        if not re.search(r"(?m)^\s*(- )?[`*]*Proof:", section):
            raise Refused("--proposal-file: section %r has no `Proof:` line (a file:line or a command)"
                          % section.splitlines()[0])
    job = _find(hub, jid) or {}
    if job.get("auditor") != "hub-improver":
        raise Refused("only a hub-improver audit job proposes a project")
    body = {"title": args.title, "proposal": proposal, "repos": [job["repo"]] + list(job.get("related_repos") or []),
            "idempotency_key": "hub-improver:%s" % jid}
    try:
        p = hub.propose_project(jid, body)
    except HubError as e:
        return _too_old(out, e, "propose-project", "v3.65", "nothing sent")
    out.write("project %s proposed; the owner approves it in chat\n" % p.get("id"))
    return 0


def _target_note(hub, jid, role, args, env, out):
    auditor, target = _audit(hub, jid, env)
    if not env.get("OPSCTL_SELFTEST_DIR"):
        text = args.text if args.text_file is None else _read_text(args.text_file, "note")
        hub.post_target_note(auditor, target, "[%s] %s" % (OUTCOMES[args.outcome], text))
    path = env.get("OPSCTL_AUDIT_OUTCOME")
    if path:
        with open(path, "w") as f:
            f.write(args.outcome)
    out.write("target note posted (%s)\n" % args.outcome)
    return 0


ACTIONS = {"board": _board, "show": _show, "chat": _chat, "history": _history, "progress": _progress, "ask": _ask, "new-repo": _new_repo, "helpmee": _helpmee, "infra-approve-from-task": _infra_approve_from_task,
           "infra-helpmee": _infra_helpmee, "imagegen": _imagegen,
           "direction": _direction, "answer": _answer,
           "qualify": _qualify, "review": _review, "pr-ready": _pr_ready, "qa-request": _qa_request, "qa": _qa, "done": _done, "pr-open": _pr_open, "pr-drop": _pr_drop,
           "finish": _finish, "mode": _mode, "flag": _flag,
           "restart": _restart, "park": _park, "attachments": _attachments, "attach": _attach, "fix-pr": _fix_pr, "fast-fix": _fast_fix, "repo-create": _repo_create, "ci-push": _ci_push,
           "handback": _handback, "finding": _finding, "followup": _followup, "spawn-fix": _spawn_fix, "target-note": _target_note,
           "propose-project": _propose_project,
           "check-result": _check_result, "check-fix": _check_fix, "check-site": _check_site, "owner-step": _owner_step,
           "owner-action": _owner_action,
           "kit-fault": _kit_fault, "touched": _touched, "proof": _proof, "browser": _browser, "connection": _connection}
