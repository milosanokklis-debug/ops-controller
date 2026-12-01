"""claude's stream-json output (one JSON object per line) as lane console entries.

Entries are `{kind, body}` for POST /console/messages: `text` `{text}`, and `tool` `{name, input, result}` once the
tool's result is in (input and result as short summaries, `error: true` for a failed tool). `status` is the line for
/console/state while a tool runs. A body stays well under the hub's 16 KB cap: long text is split.
"""
import codecs
import json

TEXT_CHUNK = 4000   # characters; even all-escaped text stays under 16 KB of JSON
INPUT_MAX, RESULT_MAX, STATUS_MAX = 300, 1000, 200
_KEYS = ("command", "file_path", "path", "pattern", "url", "query", "description", "prompt")


def _cut(s, n):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n - 3] + "..."


def summarize_input(inp):
    if isinstance(inp, dict):
        for k in _KEYS:
            if inp.get(k):
                return _cut(inp[k], INPUT_MAX)
    return _cut(json.dumps(inp, ensure_ascii=False) if inp is not None else "", INPUT_MAX)


def summarize_result(content):
    if isinstance(content, list):
        content = "\n".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return _cut(content if content is not None else "", RESULT_MAX)


class Translator:
    def __init__(self):
        self.buf = ""
        self.out = []
        self.tools = {}  # tool_use id -> {name, input}, oldest first
        self.session_id = None
        self.outcome = None
        self.result = ""
        self.context = 0  # context tokens of the last main-session assistant message

    @property
    def status(self):
        if not self.tools:
            return None
        t = list(self.tools.values())[-1]
        return _cut("%s: %s" % (t["name"], t["input"]), STATUS_MAX)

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
            text = c["text"]
            for i in range(0, len(text), TEXT_CHUNK):
                self.out.append({"kind": "text", "body": {"text": text[i:i + TEXT_CHUNK]}})
        elif who == "assistant" and kind == "tool_use":
            self.tools[c.get("id")] = {"name": str(c.get("name") or "?"), "input": summarize_input(c.get("input"))}
        elif who == "user" and kind == "tool_result" and c.get("tool_use_id") in self.tools:
            t = self.tools.pop(c["tool_use_id"])
            body = dict(t, result=summarize_result(c.get("content")))
            if c.get("is_error"):
                body["error"] = True
            self.out.append({"kind": "tool", "body": body})

    def close(self):
        """The turn ended: tools that never got a result are emitted with result null."""
        if self.buf.strip():
            self.feed("\n")
        for t in self.tools.values():
            self.out.append({"kind": "tool", "body": dict(t, result=None)})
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
