"""claude's stream-json output (one JSON object per line) as lane console entries.

Entries are `{kind, body}` for POST /console/messages: `text` `{text}` only, plus `spoken` (v3.89) on a block's last
chunk when the block ends with a `Spoken: <one or two plain sentences>` line. Tool calls are tracked but never leave
the PC as entries: `status` is the tool's name (no input) for /console/state while a tool runs. A body stays well
under the hub's 16 KB cap: long text is split.
"""
import codecs
import json
import re

TEXT_CHUNK = 4000   # characters; even all-escaped text stays under 16 KB of JSON
STATUS_MAX = 200
SPOKEN_MAX = 300    # the hub refuses over 500 (v3.89)
SPOKEN_LINE = re.compile(r"(?:\A|\n)[ \t]*Spoken:([^\n]*)\s*\Z")


def _cut(s, n):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 3] + "..."


def _speech(s):
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = " ".join(re.sub(r"[*_`#>]", "", s).split())
    if len(s) > SPOKEN_MAX:
        s = s[:SPOKEN_MAX + 1].rsplit(" ", 1)[0] if " " in s[:SPOKEN_MAX + 1] else s[:SPOKEN_MAX]
    return s


def _split_spoken(text):
    """`text` without its last-line `Spoken:` and the cleaned spoken form, or `text` and None."""
    m = SPOKEN_LINE.search(text)
    spoken = _speech(m.group(1)) if m else ""
    if not spoken:
        return text, None
    return text[:m.start()].rstrip() or spoken, spoken


class Translator:
    def __init__(self):
        self.buf = ""
        self.out = []
        self.tools = {}
        self.session_id = None
        self.outcome = None
        self.result = ""
        self.context = 0  # context tokens of the last main-session assistant message

    @property
    def status(self):
        if not self.tools:
            return None
        return _cut(list(self.tools.values())[-1], STATUS_MAX)

    def feed(self, data):
        self.buf += data
        *lines, self.buf = self.buf.split("\n")
        for ln in lines:
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if isinstance(d, dict):
                self._one(d)

    def _one(self, d):
        t = d.get("type")
        if t == "system" and d.get("subtype") == "init" and d.get("session_id"):
            self.session_id = d["session_id"]
        elif t == "result":
            self.outcome = "error" if d.get("is_error") else "done"
            self.result = str(d.get("result") or "")
            self.session_id = d.get("session_id") or self.session_id
        elif t in ("assistant", "user"):
            usage = (d.get("message") or {}).get("usage")
            if t == "assistant" and isinstance(usage, dict) and not d.get("parent_tool_use_id"):
                self.context = sum(int(usage.get(k) or 0) for k in (
                    "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
            content = (d.get("message") or {}).get("content")
            for c in content if isinstance(content, list) else []:
                if isinstance(c, dict):
                    self._block(t, c)

    def _block(self, who, c):
        kind = c.get("type")
        if who == "assistant" and kind == "text" and c.get("text"):
            text, spoken = _split_spoken(c["text"])
            for i in range(0, len(text), TEXT_CHUNK):
                self.out.append({"kind": "text", "body": {"text": text[i:i + TEXT_CHUNK]}})
            if spoken:
                self.out[-1]["body"]["spoken"] = spoken
        elif who == "assistant" and kind == "tool_use":
            self.tools[c.get("id")] = str(c.get("name") or "?")
        elif who == "user" and kind == "tool_result" and c.get("tool_use_id") in self.tools:
            del self.tools[c["tool_use_id"]]

    def close(self):
        if self.buf.strip():
            self.feed("\n")
        self.tools = {}

    def take(self):
        out, self.out = self.out, []
        return out


class LineReader:
    """The whole lines a growing log file gained since the last read, decoded as UTF-8, with `secret` replaced by
    `mask`. A partial last line waits for the next read (so a secret is never cut in two); final takes it too."""

    def __init__(self, path, secret="", mask=""):
        self.path, self.secret, self.mask = path, secret, mask
        self.dec = codecs.getincrementaldecoder("utf-8")("replace")
        self.offset, self.carry = 0, ""

    def read(self, final=False):
        if not self.path:
            return ""
        try:
            with open(self.path, "rb") as f:
                f.seek(self.offset)
                data = f.read()
        except OSError:
            return ""
        self.offset += len(data)
        text = self.carry + self.dec.decode(data, final=final)
        cut = len(text) if final else text.rfind("\n") + 1
        done, self.carry = text[:cut], text[cut:]
        return done.replace(self.secret, self.mask) if self.secret and done else done
