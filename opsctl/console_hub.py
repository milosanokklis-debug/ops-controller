"""The device side of the lane console routes (hub contract v3.16, docs/design.md "Lane console").

pending and claim are plain signed calls through the `ops-hub` CLI. The turn routes also need the turn token in an
`X-Console-Token` header, which the CLI cannot add. So for those, `ops-hub call --print` signs the request without
sending it, and opsctl sends the very same method, URL, headers and body itself, plus the token. The token never
reaches the CLI's argv or env.
"""
import json
import subprocess
import urllib.error
import urllib.request

from opsctl.hub import CliHub, HubError, Unreachable

TOKEN_HEADER = "X-Console-Token"
USER_AGENT = "opsctl-console"


class TurnGone(HubError):
    """401 bad_turn_token: the turn ended (finished, replaced by a newer claim, or expired)."""


def _parse(text):
    try:
        return json.loads(text) if text else None
    except ValueError:
        return text


class ConsoleHub:
    def __init__(self, cli="ops-hub", env=None, timeout=30):
        self.cli, self.env, self.timeout = cli, env, timeout
        self.plain = CliHub(cli=cli, env=env, timeout=timeout)

    def pending(self):
        status, data = self.plain.call("GET", "/console/pending")
        if status != 200 or not isinstance(data, dict):
            raise HubError("GET /console/pending: %d %s" % (status, data), status, data)
        return data

    def claim(self):
        status, data = self.plain.call("POST", "/console/claim", {})
        if status == 204:
            return None
        if status != 200 or not isinstance(data, dict):
            raise HubError("POST /console/claim: %d %s" % (status, data), status, data)
        return data

    def turn(self, token):
        return Turn(self, token)

    def signed(self, method, path, body):
        """(method, url, headers) of the request the CLI would send for this body string (None: no body)."""
        argv = [self.cli, "call", "--print", method, path] + ([body] if body is not None else [])
        try:
            p = subprocess.run(argv, env=self.env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                               timeout=self.timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise Unreachable("ops-hub call --print failed: %s" % e)
        lines = (p.stdout or "").split("\n")
        first = lines[0].split(" ", 1)
        if p.returncode != 0 or len(first) != 2 or not first[1].startswith(("http://", "https://")):
            raise HubError("ops-hub call --print: %s" % " ".join((p.stderr or "").split())[:200])
        headers = {}
        for line in lines[1:]:
            if not line:
                break
            k, sep, v = line.partition(": ")
            if sep:
                headers[k] = v
        return first[0], first[1], headers


class Turn:
    """The calls of one claimed turn, each with its token."""

    def __init__(self, hub, token):
        self.hub, self.token = hub, token

    def call(self, method, path, body=None):
        """(status, parsed body). Raises Unreachable when no HTTP status came back."""
        text = json.dumps(body) if body is not None else None
        method, url, headers = self.hub.signed(method, path, text)
        headers[TOKEN_HEADER] = self.token
        headers["User-Agent"] = USER_AGENT
        req = urllib.request.Request(url, data=text.encode("utf-8") if text is not None else None, method=method,
                                     headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=self.hub.timeout) as r:
                return r.status, _parse(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            return e.code, _parse(e.read().decode("utf-8", "replace"))
        except (urllib.error.URLError, OSError, ValueError) as e:
            raise Unreachable("hub unreachable: %s" % e)

    def _ok(self, method, path, body=None):
        status, data = self.call(method, path, body)
        if status == 401 and isinstance(data, dict) and data.get("error") == "bad_turn_token":
            raise TurnGone("%s %s: the turn ended" % (method, path), status, data)
        if not 200 <= status < 300:
            raise HubError("%s %s: %d %s" % (method, path, status, data), status, data)
        return data

    def append(self, messages):
        return self._ok("POST", "/console/messages", {"messages": list(messages)})

    def state(self, **fields):
        return self._ok("POST", "/console/state", fields)

    def renew(self):
        return self._ok("POST", "/console/renew", {})

    def finish(self, outcome, session_id=None, detail=None):
        """The Console, or None when the turn had already ended (a retried finish)."""
        body = {"outcome": outcome}
        if session_id:
            body["session_id"] = session_id
        if detail:
            body["detail"] = str(detail)[:2000]
        try:
            return self._ok("POST", "/console/finish", body)
        except TurnGone:
            return None
