"""A fake Chrome on the other end of the DevTools pipe, for opsctl/browser_session.py."""
import base64
import collections

from opsctl import browser_session as bs

PROFILE = "/data/Default"
MAIN = "T1"


class FakePeer:
    """Answers each call with replies[method] (a dict, or a function of the params) or {}; `queue` holds what Chrome
    sends next. A page evaluation is answered by `page` (expression prefix -> value)."""

    def __init__(self, page=None):
        self.queue = collections.deque()
        self.sent = []
        self.replies = {"Page.captureScreenshot": {"data": ""}}
        self.page = dict({"document.querySelector('#profile_path')": PROFILE, "ops.stop()": "",
                          "ops.mask()": "[]", "ops.masked()": "[]"}, **page or {})
        self.on_send = lambda m: None

    def send(self, m):
        self.sent.append(m)
        self.on_send(m)
        method, params = m["method"], m.get("params", {})
        if method == "Target.createTarget":
            self.attached(MAIN, "page", "about:blank", session="S1")
            r = {"targetId": MAIN}
        elif method == "Page.createIsolatedWorld":
            r = {"executionContextId": 7}
        elif method == "Runtime.evaluate" and method not in self.replies:
            value = next((v for k, v in self.page.items() if params["expression"].startswith(k)), None)
            r = {"result": {"value": value(params["expression"]) if callable(value) else value}}
        else:
            r = self.replies.get(method, {})
            r = r(params) if callable(r) else r
        self.queue.append({"id": m["id"], "result": r})

    def recv(self, timeout):
        return self.queue.popleft() if self.queue else None

    def event(self, method, session="S1", **params):
        self.queue.append({"method": method, "sessionId": session, "params": params})

    def attached(self, target, kind, url, session):
        self.event("Target.attachedToTarget", None, sessionId=session, waitingForDebugger=True,
                   targetInfo={"targetId": target, "type": kind, "url": url})

    def request(self, url, method="GET", kind="Document", rid="R1", body=None,
                body_type="application/x-www-form-urlencoded"):
        """body: the bytes sent; `...` for one Chrome does not show (a file)."""
        sent = {} if body is None else {
            "hasPostData": True, "postDataEntries": [{} if body is ... else {"bytes": base64.b64encode(body).decode()}]}
        self.event("Fetch.requestPaused", None, requestId=rid, resourceType=kind,
                   request=dict(sent, url=url, method=method, headers={"Content-Type": body_type}))

    def calls(self, method):
        return [m.get("params", {}) for m in self.sent if m["method"] == method]

    def outcome(self, rid="R1"):
        """What was done with the paused request: "continued", "failed" or "waiting"."""
        done = [m["method"] for m in self.sent if m.get("params", {}).get("requestId") == rid]
        return {"Fetch.continueRequest": "continued", "Fetch.failRequest": "failed"}[done[0]] if done else "waiting"


def chrome(peer, sites=("github.com",), **kw):
    c = bs.Chrome(peer, PROFILE, list(sites), quiet=0, **kw)
    c.start()
    return c
