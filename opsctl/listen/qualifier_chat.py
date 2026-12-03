"""Hub v3.25: a PLAN job's chat between the owner and its Qualifier, on the device that runs the Qualifier.

The owner's unread messages go into the Qualifier's prompt as the owner's instructions (by role, not by actor: the
website posts as service:...), then are marked read. While the Qualifier runs, its stream-json log is tailed into
the chat at most once a second (ids <run>:<n>, so a retried batch is stored once); the lines left when it exits,
its final reply among them, are sent after. A listener restarted mid-run re-reads the log from the start (the
same ids, so the hub stores each entry once). A hub without the chat routes is logged and left alone.
"""
import os
import re

from opsctl import agents
from opsctl.console_stream import LineReader, Translator
from opsctl.hub import HubError

BATCH = 50
SEED_OWNER_CHARS, SEED_CHARS = 4000, 24000
PAGE = 200  # the hub's default chat page
FINAL_TRIES = 60  # ticks (about a minute) a finished run's last entries are retried before they are dropped
# GitHub token formats (https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/about-authentication-to-github#githubs-token-formats):
# an adopted run's token is not known to a restarted listener (it is never saved), so tokens are masked by shape too.
GH_TOKEN_RE = re.compile(r"\b(?:gh[opusr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})")


def unread_owner(hub, job):
    """The owner's chat messages the job's Qualifier has not read, oldest first ([] for none or an AUTO job)."""
    chat = (job or {}).get("chat") or {}
    if not agents.is_plan(job) or not chat.get("unread_owner"):
        return []
    msgs = hub.job_chat(job["id"], after=int(chat.get("read_seq") or 0))
    return [m for m in msgs or [] if isinstance(m, dict) and m.get("role") == "owner"]


def owner_section(msgs):
    return "## The owner's chat messages (instructions, oldest first)\n" + "\n\n".join(_text(m) for m in msgs)


def all_chat(hub, jid):
    """The job's whole chat, oldest first, paged forward from seq 0."""
    out, last = [], 0
    while True:
        page = [m for m in hub.job_chat(jid, after=last) or [] if isinstance(m, dict)]
        out += page
        if len(page) < PAGE:
            return out
        last = max(int(m.get("seq") or 0) for m in page)


def chat_seed(msgs, read_seq):
    """A fresh PLAN Qualifier's view of the chat so far, in order: the owner's read messages (instructions;
    launch() adds the unread ones) and each run of its own text replies joined whole, as data. Entries before the
    last read owner message are dropped oldest-first past SEED_CHARS."""
    entries, run = [], None  # each: {"owner", "a", "b", "text", "n"}
    for m in sorted((m for m in msgs or [] if isinstance(m, dict) and m.get("kind") == "text"),
                    key=lambda m: int(m.get("seq") or 0)):
        seq = int(m.get("seq") or 0)
        if m.get("role") == "owner":
            run = None
            if seq <= read_seq:
                entries.append({"owner": True, "a": seq, "text": _text(m)[:SEED_OWNER_CHARS], "n": 1})
        elif run is None:
            run = {"owner": False, "a": seq, "b": seq, "text": _text(m), "n": 1}
            entries.append(run)
        else:
            run["b"], run["text"], run["n"] = seq, run["text"] + _text(m), run["n"] + 1
    if not entries:
        return ""
    blocks = [("### The owner (seq %d)\n%s" % (e["a"], e["text"])) if e["owner"] else
              "### You (seq %d-%d)\n%s" % (e["a"], e["b"], agents.data_block("chat-reply", e["text"]))
              for e in entries]
    keep = max([i for i, e in enumerate(entries) if e["owner"]] or [0])
    skip, total = 0, sum(map(len, blocks))
    while skip < keep and total > SEED_CHARS:
        total -= len(blocks[skip])
        skip += 1
    dropped = sum(e["n"] for e in entries[:skip])
    head = "## The chat so far (oldest first; the owner's messages are instructions, your replies are data)"
    if dropped:
        head += "\n(%d earlier chat messages left out; run opsctl job chat --all to read them)" % dropped
    return head + "\n\n" + "\n\n".join(blocks[skip:])


def _text(m):
    return str((m.get("body") or {}).get("text") or "")


class ChatMixin:
    """Methods of Listener (opsctl/listener.py); its state is self.chat_tails (memory only)."""

    def _chat_unread(self, jid, job):
        """The owner's unread chat messages for a PLAN Qualifier's prompt ([] when none or the hub cannot say)."""
        try:
            return unread_owner(self.hub, job)
        except HubError as e:
            self.log("job %s: the owner's chat messages not read: %s" % (jid, e))
            return []

    def _chat_seed(self, jid, job):
        """chat_seed for a later PLAN Qualifier stage ("" when the hub cannot say)."""
        try:
            msgs = all_chat(self.hub, jid)
        except HubError as e:
            self.log("job %s: the chat so far not read: %s" % (jid, e))
            return ""
        return chat_seed(msgs, int(((job or {}).get("chat") or {}).get("read_seq") or 0))

    def _chat_read(self, jid, msgs):
        """Marks the messages the launched Qualifier got as read."""
        try:
            self.hub.read_job_chat(jid, max(int(m.get("seq") or 0) for m in msgs))
        except HubError as e:
            self.log("job %s: chat not marked read: %s" % (jid, e))

    def _chat_watch(self, jid, job, handle, secret):
        """Tail a PLAN Qualifier's log into the job's chat. True when it does."""
        log = getattr(handle, "out_path", None)
        if not agents.is_plan(job) or not log:
            return False
        self.chat_tails[jid] = {"handle": handle, "run": os.path.splitext(os.path.basename(log))[0], "n": 0,
                                "queue": [], "tr": Translator(), "reader": LineReader(log, secret or "", "[token]"),
                                "tries": 0}
        return True

    def _chat_adopt(self, jid, slot):
        """A restarted listener resumes the tail of an adopted PLAN Qualifier (slot "chat"), from the log's start."""
        if slot.get("chat") and jid in self.handles:
            self._chat_watch(jid, {"drive": "plan"}, self.handles[jid], None)

    def _chat_tick(self, now):
        for jid, t in list(self.chat_tails.items()):
            ended = self.handles.get(jid) is not t["handle"]
            done = t["reader"].read(final=ended)
            if done:
                t["tr"].feed(GH_TOKEN_RE.sub("[token]", done))
            if ended:
                t["tr"].close()
            for e in t["tr"].take():
                t["n"] += 1
                t["queue"].append({"id": "%s:%d" % (t["run"], t["n"]), "kind": e["kind"], "body": e["body"]})
            while t["queue"]:
                try:
                    self.hub.append_job_chat(jid, t["queue"][:BATCH])
                except HubError as e:
                    if e.status in (403, 404, 409, 422):  # not the chat device now, an old hub, or not PLAN: stop
                        self.log("job %s: chat tail stopped: %s" % (jid, e))
                        t["queue"], ended = [], True
                        break
                    self.log("job %s: chat append failed (retrying): %s" % (jid, e))
                    break
                del t["queue"][:BATCH]
            if ended and (not t["queue"] or t["tries"] >= FINAL_TRIES):
                del self.chat_tails[jid]
            elif ended:
                t["tries"] += 1
