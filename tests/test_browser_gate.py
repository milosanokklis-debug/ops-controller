"""Per-lane browser, step 5: stop screens, the owner's confirmation of one write, redaction, tokens, screenshots."""
import base64
import datetime
import gzip
import json
import os
import shutil
import stat
import struct
import types
import unittest
import zlib

from opsctl import agents, browser_gate as bg, browser_session as bs
from opsctl.hub import HubError
from tests import test_browser_session as t3
from tests.browser_fakes import FakePeer, chrome
from tests.fakes import tmpdir
from tests.memhub3 import World

NEW = "https://github.com/settings/tokens/new?description=x"
POST = "https://github.com/settings/tokens?return=1"
SITE = "service:" + agents.OWNER_SITE_CLIENTS[0]
TOKEN = "ghp_" + "a1B2" * 9


class Case(unittest.TestCase):
    def setUp(self):
        t = tmpdir()
        self.addCleanup(t.cleanup)
        self.home = os.path.realpath(t.name)
        self.w = World()
        self.hub = self.w.device("d1", "personal")
        self.jid = self.w.create_job("personal", "me/app", "Fix the login", "x")
        self.w.jobs[self.jid]["state"] = "approved"
        self.hub.claim_stage("approved")
        self.env = {"HOME": self.home, "PATH": os.environ["PATH"], "OPSCTL_STATE_DIR": os.path.join(self.home, "s"),
                    "OPSCTL_JOB_ID": self.jid, "OPSCTL_ROLE": "devops",
                    "OPSCTL_SETTINGS": os.path.join(self.home, "settings.json")}
        os.mkdir(self.env["OPSCTL_STATE_DIR"])
        self.lane()
        self.page = {"location.href": NEW, "ops.stop()": "", "ops.point(": {"x": 5, "y": 5, "label": "Generate token"},
                     "ops.form(": {"title": "New token", "text": "", "fields": [["Note", "ci"], ["Expiration", "30 days"]]},
                     "ops.fill(": "type", "ops.tokens()": [],
                     "ops.snapshot()": {"title": "New token", "text": "hello", "controls": []}}

    def lane(self):
        with open(self.env["OPSCTL_SETTINGS"], "w") as f:
            json.dump({"lane": "personal"}, f)

    def holder(self, post=POST, method="POST", kind="Document", **body):
        """A session on a page where a click makes this request."""
        self.peer = FakePeer(self.page)
        c = chrome(self.peer)

        def on_send(m):
            if m["method"] == "Input.dispatchMouseEvent" and m["params"]["type"] == "mouseReleased" and post:
                self.peer.request(post, method=method, kind=kind, rid="W", **body)
        self.peer.on_send = on_send
        return bs.Holder(self.env, types.SimpleNamespace(chrome=c), self.hub, now=lambda: self.w.now)

    def do(self, op, holder=None, **request):
        return (holder or self.holder()).handle(dict(request, op=op))

    def click(self, **kw):
        """(exit code, what became of the write) of one click in a new session."""
        code, self.text, self.over = self.do("click", self.holder(**kw), ref=1)
        return code, self.peer.outcome("W")

    def questions(self, prefix=""):
        return [q for q in self.w.questions if q["audience"] == "owner" and q["text"].startswith(prefix)]

    def answer(self, text, who="person:owner", at=None):
        q = self.questions()[-1]
        self.w._answer(q["id"], text, who)
        q["answered_at"] = self.w.now if at is None else at

    def inputs(self):
        return [m["method"] for m in self.peer.sent if m["method"].startswith("Input.")]


class StopTest(Case):
    def test_a_stop_element_ends_the_session_before_any_input_and_asks_the_owner_once(self):
        for what in ("a password field", "a one-time-code field", "a passkey prompt", "a CAPTCHA"):
            self.page["ops.stop()"] = what
            for op, request in (("click", {"ref": 1}), ("type", {"ref": 1, "text": "x"}), ("goto", {"url": NEW}),
                                ("snapshot", {}), ("screenshot", {}), ("save-token", {"name": "NEW_TOKEN"})):
                code, text, over = self.do(op, **request)
                self.assertEqual((code, over), (3, True), (what, op))
                self.assertEqual(self.inputs(), [])
                self.assertNotIn("hello", text)
        self.assertEqual(len(self.questions()), 1)
        q = self.questions(bg.SIGN_IN)[0]["text"]
        self.assertTrue(q.startswith("HELPMEE (browser sign-in)"))
        self.assertIn("a password field", q)
        self.assertIn("`done`", q)
        self.assertNotIn("description=x", q)

    def test_a_sign_in_page_stops_by_its_address(self):
        for path in ("login", "session", "sessions/two-factor/app", "login/device", "account_verifications",
                     "orgs/me/sso"):
            self.page["location.href"] = "https://github.com/%s?x=1" % path
            self.assertEqual(self.do("snapshot")[0], 3, path)
        for path in ("me/login", "login/oauth/authorize", "settings/tokens"):
            self.page["location.href"] = "https://github.com/%s" % path
            self.assertEqual(self.do("snapshot")[0], 0, path)

    def test_a_stop_screen_after_a_click_stops_too(self):
        looks = iter(["", "a password field"])
        self.page["ops.stop()"] = lambda e: next(looks)
        self.assertEqual(self.click(post=None)[0], 3)

    def test_a_page_that_cannot_be_judged_gets_no_input(self):
        for unknown in (None, 7):
            self.page["ops.stop()"] = unknown
            code, _ = self.click()
            self.assertEqual((code, self.inputs()), (2, []))

    def test_a_refused_question_becomes_a_helpmee_flag(self):
        self.page["ops.stop()"] = "a CAPTCHA"
        self.hub.ask = lambda *a, **k: (_ for _ in ()).throw(HubError("bad_state", 409))
        self.assertEqual(self.do("snapshot")[0], 3)
        flag = self.w.active_flag(self.jid, "helpmee")
        self.assertTrue(flag["reason"].startswith(bg.SIGN_IN))

    def test_an_owner_who_could_not_be_asked_is_not_reported_as_asked(self):
        self.hub.set_flag(self.jid, "helpmee", "pay the bill")
        self.page["ops.stop()"] = "a CAPTCHA"
        self.hub.ask = lambda *a, **k: (_ for _ in ()).throw(HubError("bad_state", 409))
        code, text, _ = self.do("snapshot")
        self.assertEqual(code, 2)
        self.assertIn("could not be asked", text)


class ConfirmTest(Case):
    def test_an_unconfirmed_write_is_held_and_asked_with_what_it_does(self):
        self.assertEqual(self.click(), (3, "failed"))
        self.assertTrue(self.over)
        q = self.questions(bg.CONFIRM)[0]["text"]
        for want in ("HELPMEE (browser confirm)", "Generate token", "github.com/settings/tokens/new",
                     "POST github.com/settings/tokens", "Note", "30 days", "`yes`"):
            self.assertIn(want, q)
        for no in ("return=1", "description=x"):
            self.assertNotIn(no, q)

    def test_the_owners_yes_lets_it_through_once(self):
        for who in ("person:owner", "console:personal", SITE):
            self.assertEqual(self.click(), (3, "failed"), who)
            self.answer("Yes.", who)
            self.assertEqual(self.click(), (0, "continued"), who)
        self.assertEqual(self.click(), (3, "failed"))
        self.assertEqual(len(self.questions(bg.CONFIRM)), 4)

    def test_iso_times_of_the_real_hub_count(self):
        self.click()
        iso = datetime.datetime.fromtimestamp(self.w.now - 60, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        self.answer("yes", at=iso)
        self.assertEqual(self.click(), (0, "continued"))

    def test_only_the_owner_confirms(self):
        for who in ("device:d1", "console:work", "mcp:x", "concierge", "service:other", "hub", "", None):
            self.click()
            self.answer("yes", who)
            self.assertEqual(self.click()[1], "failed", who)

    def test_an_old_or_undated_yes_does_not_count(self):
        self.click()
        for at in (self.w.now - 86401, "yesterday", self.w.now + 9999):
            self.answer("yes", at=at)
            self.assertEqual(self.click()[1], "failed", at)

    def test_a_yes_counts_for_that_button_form_page_and_request_only(self):
        self.click()
        self.answer("yes")
        base = dict(self.page)
        for change in ({"ops.point(": {"x": 5, "y": 5, "label": "Delete"}},
                       {"ops.form(": {"title": "New token", "text": "", "fields": [["Note", "other"]]}},
                       {"location.href": "https://github.com/settings/apps/new"},
                       {"location.href": NEW + "&target=other"}):
            self.page = dict(base, **change)
            self.assertEqual(self.click()[1], "failed", change)
        self.page = base
        self.assertEqual(self.click(post="https://github.com/settings/keys")[1], "failed")
        self.assertEqual(self.click(post=POST + "&repo=b")[1], "failed")
        self.assertEqual(self.click(method="DELETE")[1], "failed")
        self.assertEqual(self.click(), (0, "continued"))

    def test_a_yes_counts_for_what_is_really_sent(self):
        def form(user, token):
            return b"authenticity_token=%s&timestamp=%s&member=%s&_method=delete" % (token, token, user)
        self.click(body=form(b"mallory", b"t1"))
        q = self.questions()[0]["text"]
        self.assertIn("- member: 'mallory'", q)
        self.assertIn("Not compared, new on each page: authenticity_token, timestamp", q)
        self.assertNotIn("t1", q)
        self.answer("yes")
        self.assertEqual(self.click(body=form(b"alice", b"t2"))[1], "failed")
        self.assertEqual(self.click()[1], "failed")
        self.assertEqual(self.click(body=form(b"mallory", b"t3")), (0, "continued"))

    def test_a_sent_value_the_question_cuts_or_hides_is_compared_whole(self):
        for one, other in ((b"x" * 90 + b"a", b"x" * 90 + b"b"), (TOKEN.encode(), TOKEN[:-1].encode() + b"9")):
            self.click(body=b"member=" + one)
            self.answer("yes")
            self.assertEqual(self.click(body=b"member=" + other)[1], "failed")
            self.answer("no")
            self.assertEqual(self.click(body=b"member=" + one)[1], "continued")

    def test_a_field_name_made_anew_does_not_void_the_yes(self):
        def form(name):
            return (b"authenticity_token=a&authenticity_token=b&timestamp=1&timestamp_secret=c&required_field_" + name
                    + b"=&member=mallory")
        self.click(body=form(b"1a2b"))
        self.assertIn("each page: authenticity_token, timestamp, timestamp_secret, required_field_*\n",
                      self.questions()[0]["text"])
        self.answer("yes")
        self.assertEqual(self.click(body=form(b"9f3c")), (0, "continued"))

    def test_a_password_or_key_in_the_body_is_held_and_not_asked(self):
        for kw in ({"body": b"user%5Bpassword%5D=hunter2pw&member=mallory"},
                   {"body": b"ssh_key%5Bkey%5D=ssh-ed25519+hunter2pw"},
                   {"body": b'{"password": "hunter2pw"}', "body_type": "application/json"}):
            self.assertEqual(self.click(**kw), (2, "failed"))
            self.assertIn("himself", self.text)
            self.assertNotIn("hunter2pw", self.text + json.dumps(self.w.jobs[self.jid], default=str))
        self.assertEqual(self.questions(), [])

    def question(self, fields=(), **request):
        form = {"title": "t", "text": "", "fields": list(fields)}
        request = dict({"url": POST, "method": "POST"}, **request)
        return bg.Action(NEW, "Save", form).text(request)

    def sending(self, data, kind="application/x-www-form-urlencoded", fields=()):
        return self.question(fields, hasPostData=True, headers={"content-type": kind},
                             postDataEntries=[{"bytes": base64.b64encode(data).decode()}])

    def test_secret_fields_are_hidden_by_name_and_settings_are_shown(self):
        for name in ("password", "user[password]", "pwd", "passcode", "PIN", "otp", "app_otp", "client_secret",
                     "secret_value", "Secret", "verification_code", "code", "newPassword", "clientSecret", "accessCode", "userPin", "newPwd",
                     "otpCode", "secret_key", "private_key", "apiKey", "APIKey", "token", "newpassword"):
            q = self.question([[name, "hunter2pw"]])
            self.assertNotIn("hunter2pw", q, name)
            self.assertIn("(hidden)", q, name)
            for data, kind in ((name + "=hunter2pw", "application/x-www-form-urlencoded"),
                               (json.dumps({"a": [{name: "hunter2pw"}]}), "application/json")):
                with self.assertRaises(ValueError, msg=name) as e:
                    self.sending(data.encode(), kind)
                self.assertNotIn("hunter2pw", str(e.exception))
        for name in ("secret_scanning", "footprint", "pinned", "code_review", "pass_through", "password_login", "tokenName", "keyboard"):
            for q in (self.question([[name, "disable"]]), self.sending(name.encode() + b"=disable"),
                      self.sending(json.dumps({name: "disable"}).encode(), "application/json")):
                self.assertIn("disable", q, name)

    def test_a_json_body_nested_too_deep_to_read_is_held(self):
        code, text, _ = self.do("click", self.holder(body=b"[" * 200000, body_type="application/json"), ref=1)
        self.assertEqual((code, self.peer.outcome("W"), self.questions()), (2, "failed", []))

    def test_json_text_is_readable(self):
        self.assertIn("Zo\u00eb", self.sending(json.dumps({"note": "Zo\u00eb"}).encode(), "application/json"))

    def test_a_json_body_is_listed_by_name(self):
        q = self.sending(b'{"private": false, "in": {"note": "a"}}', "application/json")
        self.assertIn("- private: 'false'", q)
        self.assertIn("- in.note: '\"a\"'", q)
        self.assertIn("- note: '\"a\"'", self.sending(b'{"note": "a"}'))
        self.assertNotEqual(self.sending(b'{"a": {"b": 1}}', "application/json"),
                            self.sending(b'{"a.b": 1}', "application/json"))

    def test_bytes_that_are_no_text_are_compared(self):
        self.click(body=b"m=%FF")
        self.answer("yes")
        for other in (b"m=%FE", b"m=%5Cxff", b"m=%EF%BF%BD"):
            self.assertEqual(self.click(body=other)[1], "failed", other)

    def test_a_multipart_or_json_body_is_compared_too(self):
        def parts(user, mark):
            return {"body": ("--%s\r\nContent-Disposition: form-data; name=\"member\"\r\n\r\n%s\r\n--%s--\r\n"
                             % (mark, user, mark)).encode(), "body_type": "multipart/form-data; boundary=" + mark}
        self.click(**parts("mallory", "b1"))
        self.assertIn("- member: 'mallory'", self.questions()[0]["text"])
        self.answer("yes")
        self.assertEqual(self.click(**parts("alice", "b2"))[1], "failed")
        self.assertEqual(self.click(**parts("mallory", "b3")), (0, "continued"))
        self.click(body=b'{"member": "mallory"}', body_type="application/json")
        self.answer("yes")
        self.assertEqual(self.click(body=b'{"member": "alice"}', body_type="application/json")[1], "failed")

    def test_a_body_that_cannot_be_shown_is_held_and_not_asked(self):
        code, _ = self.click(body=...)
        self.assertEqual((code, self.peer.outcome("W"), self.questions()), (2, "failed", []))

    def test_any_answer_but_yes_is_a_no_and_is_not_asked_again(self):
        self.click()
        self.answer("no, use the CLI")
        self.assertEqual(self.click(), (2, "failed"))
        self.assertIn("owner", self.text)
        self.assertEqual(len(self.questions()), 1)

    def test_an_open_question_is_not_asked_twice(self):
        self.click()
        self.assertEqual(self.click(), (3, "failed"))
        self.assertEqual(len(self.questions()), 1)

    def test_one_yes_lets_one_request_through(self):
        self.click()
        self.answer("yes")
        h = self.holder()
        first = self.peer.on_send

        def twice(m):
            first(m)
            if m["method"] == "Input.dispatchMouseEvent" and m["params"]["type"] == "mouseReleased":
                self.peer.request(POST, method="POST", rid="W2")
        self.peer.on_send = twice
        self.do("click", h, ref=1)
        self.assertEqual((self.peer.outcome("W"), self.peer.outcome("W2")), ("continued", "failed"))

    def test_a_used_yes_stays_used_when_the_jobs_temp_folder_is_swept(self):
        self.click()
        self.answer("yes")
        self.assertEqual(self.click(), (0, "continued"))
        shutil.rmtree(os.path.join(self.env["OPSCTL_STATE_DIR"], "tmp"), ignore_errors=True)
        self.assertEqual(self.click()[1], "failed")

    def test_the_question_names_the_parameters_of_both_addresses_without_values(self):
        self.click()
        text = self.questions()[0]["text"]
        self.assertIn("github.com/settings/tokens/new (with description)", text)
        self.assertIn("POST github.com/settings/tokens (with return)", text)

    def test_background_writes_are_held_without_a_question(self):
        self.assertEqual(self.click(kind="Ping"), (0, "failed"))
        self.assertEqual(self.click(post="https://github.com/_private/browser/stats"), (0, "failed"))
        h = self.holder(post=None)
        self.peer.request("https://github.com/notifications/x", method="POST", kind="XHR", rid="W")
        code, text, _ = self.do("snapshot", h)
        self.assertEqual((code, self.peer.outcome("W"), self.questions()), (0, "failed", []))
        self.assertIn("held POST github.com/notifications/x", text)

    def test_a_hub_that_cannot_be_read_holds_the_write(self):
        self.click()
        self.answer("yes")
        h = self.holder()
        self.hub.job = lambda *a, **k: (_ for _ in ()).throw(HubError("down", 500))
        code, text, _ = self.do("click", h, ref=1)
        self.assertEqual(code, 2)
        self.assertIn("down", text)
        self.assertIsNone(self.w.active_flag(self.jid, "helpmee"))
        self.assertEqual(self.peer.outcome("W"), "failed")

    def test_a_known_oauth_app_with_no_new_scope_needs_no_question(self):
        url = "https://github.com/login/oauth/authorize"
        self.page["location.href"] = url + "?client_id=1"
        self.page["ops.point("] = {"x": 5, "y": 5, "label": "Authorize Claude"}

        def text(t):
            self.page["ops.form("] = {"title": "Authorize", "text": t, "fields": []}
        text("Reauthorization required\nClaude by anthropic")
        self.assertEqual(self.click(post=url), (0, "continued"))
        self.assertEqual(self.questions(), [])
        for t in ("Claude wants to access your account", "Reauthorization required\nNew permissions requested",
                  "Reauthorization required\nadditional access to your repositories",
                  "Reauthorization required\nFull control of private repositories",
                  "Reauthorization required\nRepositories\nPublic and private", ""):
            text(t)
            self.assertEqual(self.click(post=url)[1], "failed", t)
        text("Reauthorization required\nClaude by anthropic")
        self.assertEqual(self.click(post="https://github.com/settings/tokens")[1], "failed")

    def test_a_known_oauth_app_gets_one_request_per_click(self):
        url = "https://github.com/login/oauth/authorize"
        self.page["location.href"] = url
        self.page["ops.point("] = {"x": 5, "y": 5, "label": "Authorize Claude"}
        self.page["ops.form("] = {"title": "Authorize", "text": "Reauthorization required", "fields": []}
        h = self.holder(post=url)
        self.peer.request(url, method="POST", rid="early")
        first = self.peer.on_send

        def twice(m):
            first(m)
            if m["method"] == "Input.dispatchMouseEvent" and m["params"]["type"] == "mouseReleased":
                self.peer.request(url, method="POST", rid="W2")
        self.peer.on_send = twice
        self.do("click", h, ref=1)
        self.assertEqual([self.peer.outcome(r) for r in ("early", "W", "W2")], ["failed", "continued", "failed"])

    def test_a_change_the_question_has_no_room_for_needs_a_new_yes(self):
        def note(v):
            self.page["ops.form("] = {"title": "New token", "text": "", "fields": [["Note", "x" * 90 + v]]}
        note("a")
        self.click()
        self.answer("yes")
        note("b")
        self.assertEqual(self.click()[1], "failed")
        note("a")
        self.assertEqual(self.click()[1], "continued")

    def test_the_owner_reads_every_value_that_is_sent(self):
        scopes = ["scope%d" % i for i in range(14)] + ["delete_repo"]
        q = self.sending("&".join("scopes=" + s for s in scopes).encode(),
                         fields=[[s, "on"] for s in scopes] + [["admin:org", "off"], ["gist", "off"]])
        for s in scopes:
            self.assertIn("- scopes: '%s'" % s, q)
            self.assertIn("- %s: 'on'" % s, q)
        self.assertIn("\nOff or not ticked: admin:org, gist\n", q)

    def test_a_cut_value_says_so(self):
        self.assertIn("- note: '%s... (cut)'" % ("x" * 80), self.question([["note", "x" * 81]]))
        self.assertNotIn("(cut)", self.question([["note", "x" * 80]]))

    def test_what_is_sent_is_never_cut(self):
        scope = "read:user user:email notifications read:org gist workflow write:packages admin:org delete_repo"
        name = "permission[" + "a" * 80 + "][write]"
        for q in (self.sending(b"scope=" + scope.replace(" ", "+").encode()),
                  self.sending(json.dumps({"scope": scope}).encode(), "application/json")):
            self.assertIn(scope, q)
        self.assertIn("- %s: '1'" % name, self.sending(name.encode() + b"=1"))
        self.assertIn("- note: 'a\\n\\nb  c'", self.sending(b"note=a%0A%0Ab++c"))
        names = ["param_number_%d" % i for i in range(12)] + ["delete_repo"]
        q = self.question(url="https://github.com/x?" + "&".join(n + "=1" for n in names))
        self.assertIn("It sends: POST github.com/x (with %s)" % ", ".join(names), q)

    def test_a_body_the_owner_could_not_read_right_is_held(self):
        for data, kind in ((b"password s3cr3t", "text/plain"), (b"plain words", "text/plain"),
                           (b"pin=1234&otp=s3cr3t", "text/plain"),
                           (b'{"password": "s3cr3t"}', "application/x-www-form-urlencoded"),
                           (b' [{"password": "s3cr3t"}]', "application/x-www-form-urlencoded"),
                           (b'{"secret": {"data": "s3cr3t"}}', "application/json"),
                           (b"token[raw]=s3cr3t", "application/x-www-form-urlencoded"),
                           (base64.b64encode(b"scope=admin:org delete_repo 1"), "text/plain"),
                           (gzip.compress(b"scope=admin:org"), "text/plain"),
                           (b'{"scope": "admin:org", "scope": "read"}', "application/json"),
                           (b'{"a": [{"scope": "admin:org", "scope": "read"}]}', "application/json")):
            with self.assertRaises(ValueError) as e:
                self.sending(data, kind)
            self.assertNotIn("s3cr3t", str(e.exception))

    def test_a_question_too_long_for_the_hub_is_held_and_not_asked(self):
        def body(n):
            return b"&".join(b"f%02d=" % i + b"x" * 80 for i in range(n))
        self.click(body=body(30))
        self.answer("yes")
        self.assertEqual(self.click(body=body(30)), (0, "continued"))
        self.assertEqual(self.click(body=body(60)), (2, "failed"))
        self.assertIn("too long", self.text)
        self.assertEqual(len(self.questions()), 1)

    def test_a_label_that_changes_before_the_click_is_not_clicked(self):
        labels = iter(["Cancel", "Delete account"])
        self.page["ops.point("] = lambda e: {"x": 5, "y": 5, "label": next(labels)}
        self.assertEqual(self.click()[0], 2)
        self.assertEqual(self.inputs(), [])


class LogTest(Case):
    def test_every_action_posts_site_path_and_action_first(self):
        for op, request, want in (("goto", {"url": NEW}, "goto"), ("click", {"ref": 1}, "click 'Generate token'"),
                                  ("type", {"ref": 1, "text": "my words"}, "type into"), ("snapshot", {}, "snapshot"),
                                  ("screenshot", {}, "screenshot")):
            self.w.progress.clear()
            h = self.holder(post=None)
            self.do(op, h, **request)
            text = self.w.progress[0]["text"]
            self.assertIn(want, text)
            self.assertIn("github.com/settings/tokens/new", text)
            self.assertNotIn("description=x", text)
            self.assertNotIn("my words", text)

    def test_no_log_no_action(self):
        h = self.holder()
        self.hub.progress = lambda *a, **k: (_ for _ in ()).throw(HubError("down", 500))
        for op, request in (("goto", {"url": NEW}), ("click", {"ref": 1}), ("type", {"ref": 1, "text": "x"})):
            self.assertEqual(self.do(op, h, **request)[0], 2)
        self.assertEqual(self.inputs(), [])
        self.assertNotIn(NEW, [c["url"] for c in self.peer.calls("Page.navigate")])

    def test_a_token_or_code_on_the_page_reaches_no_output_and_no_log(self):
        codes = (TOKEN, "github_pat_" + "x9" * 20, "1a2b3-c4d5e", "f" * 20 + "0123456789abcdef")
        everything = " ".join(codes)
        self.page["ops.snapshot()"] = {"title": everything, "text": "Copy it now: %s bye" % everything, "controls": [
            {"ref": 0, "kind": "a", "label": everything, "path": "/x/" + TOKEN, "disabled": False, "checked": False}]}
        self.page["ops.point("] = {"x": 5, "y": 5, "label": everything[:120]}
        self.page["ops.form("] = {"title": everything, "text": "", "fields": [["Value", everything]]}
        self.page["location.href"] = "https://github.com/reset/" + TOKEN
        said = [self.do(op, **r)[1] for op, r in (("snapshot", {}), ("click", {"ref": 0}), ("type", {"ref": 0, "text": "x"}))]
        said += [p["text"] for p in self.w.progress] + [q["text"] for q in self.w.questions]
        self.assertGreater(len(said), 6)
        for code in codes:
            self.assertNotIn(code, "\n".join(said))
        self.assertIn("bye", said[0])

    def test_a_token_is_not_typed(self):
        self.assertEqual(self.do("type", ref=1, text=TOKEN)[0], 2)
        self.assertEqual(self.inputs(), [])


class SaveTokenTest(Case):
    def setUp(self):
        super().setUp()
        self.store = os.path.join(self.home, ".config", "ops", bg.STORE)
        self.page["ops.tokens()"] = [TOKEN]

    def read(self):
        with open(self.store) as f:
            return f.read()

    def test_a_token_moves_to_the_store_and_only_its_name_is_told(self):
        os.makedirs(os.path.dirname(self.store))
        with open(self.store, "w") as f:
            f.write("OLD=1")
        code, text, _ = self.do("save-token", name="NEW_TOKEN")
        self.assertEqual(code, 0, text)
        self.assertEqual(self.read(), "OLD=1\nNEW_TOKEN=%s\n" % TOKEN)
        self.assertIn("NEW_TOKEN", text)
        self.assertNotIn(TOKEN, text + json.dumps(self.w.progress))
        self.assertEqual(stat.S_IMODE(os.stat(self.store).st_mode), 0o600)

    def test_the_store_is_made_when_missing(self):
        self.assertEqual(self.do("save-token", name="NEW_TOKEN")[0], 0)
        self.assertEqual(stat.S_IMODE(os.stat(self.store).st_mode), 0o600)

    def test_a_linked_store_is_not_followed(self):
        os.makedirs(os.path.dirname(self.store))
        os.symlink(os.path.join(self.home, "elsewhere"), self.store)
        code, text, _ = self.do("save-token", name="NEW_TOKEN")
        self.assertEqual(code, 2)
        self.assertIn("could not be written", text)
        self.assertFalse(os.path.exists(os.path.join(self.home, "elsewhere")))

    def test_an_existing_name_a_bad_name_and_an_unclear_page_are_refused(self):
        self.do("save-token", name="NEW_TOKEN")
        before = self.read()
        self.assertEqual(self.do("save-token", name="NEW_TOKEN")[0], 2)
        for name in ("lower", "A B", "X=1\nY", "", "PATH;rm"):
            self.assertEqual(self.do("save-token", name=name)[0], 2, name)
        for tokens in ([], [TOKEN, TOKEN[:-1] + "Z"], ["hunter2"], None):
            self.page["ops.tokens()"] = tokens
            code, text, _ = self.do("save-token", name="OTHER")
            self.assertEqual(code, 2)
            self.assertNotIn("hunter2", text)
        self.assertEqual(self.read(), before)


class WaitingTest(Case):
    def job(self):
        return self.hub.job(self.jid)

    def test_hub_times_without_a_zone_are_utc(self):
        self.assertEqual(bg.seconds("2026-12-21T10:00:00"), bg.seconds("2026-12-21T10:00:00Z"))

    def test_waiting_names_the_newest_browser_question(self):
        self.assertIsNone(bg.waiting(self.job()))
        self.hub.ask(self.jid, "HELPMEE (other): x", audience="owner")
        self.assertIsNone(bg.waiting(self.job()))
        self.hub.ask(self.jid, bg.SIGN_IN + ": x", audience="owner")
        self.assertTrue(bg.waiting(self.job())["open"])
        self.answer("done")
        self.assertFalse(bg.waiting(self.job())["open"])


@unittest.skipUnless(shutil.which("google-chrome"), "no google-chrome here")
class RealPageTest(Case):
    """The page functions in the real Chrome, on local pages."""

    def setUp(self):
        super().setUp()
        self.real = t3.RealChromeTest("test_only_allowed_hosts_and_only_reads_reach_a_server")
        self.real.setUp()
        self.addCleanup(self.real.doCleanups)

    def open(self, body):
        """A fresh page with this body in one session per test."""
        t3.Site.body = "<!doctype html><title>t</title><body style='background:#fff'>" + body
        if not hasattr(self, "h"):
            self.h = bs.Holder(self.env, self.real.session(), self.hub, now=lambda: self.w.now)
        return self.h.handle({"op": "goto", "url": "http://ok.localhost:%d/" % self.real.port})

    def test_stop_elements(self):
        for body in ("<input type=password>", "<input autocomplete=one-time-code>", "<input name=otp>",
                     "<input id=app_totp placeholder=XXXXXX>", "<button>Use passkey</button>",
                     "<iframe src='https://x.evil.test/captcha/api' width=99 height=99></iframe>",
                     "<div class='h-captcha' style='width:9px;height:9px'></div>",
                     "<div id=h></div><script>h.attachShadow({mode:'open'}).innerHTML='<input type=password>'</script>",
                     "<iframe srcdoc='<input type=password>'></iframe>",
                     "<label for=c>Verification code</label><input id=c name=code>"):
            self.assertEqual(self.open(body)[0], 3, body)
        for body in ("<p>password</p>", "<input name=note>", "<input type=password style='display:none'>",
                     "<input type=checkbox name=user_code_scanning>"):
            self.assertEqual(self.open(body)[0], 0, body)

    def test_a_form_goes_through_after_the_owners_yes(self):
        form = ("<form method=post action='/made?x=1'><label>Note <input name=n></label><select name=d aria-label=Days>"
                "<option>7 days<option>30 days</select><button>Create</button></form>")

        def attempt():
            self.assertEqual(self.open(form)[0], 0)
            self.assertEqual(self.h.handle({"op": "type", "ref": 0, "text": "ci"})[0], 0)
            self.assertEqual(self.h.handle({"op": "type", "ref": 1, "text": "30 days"})[0], 0)
            return self.h.handle({"op": "click", "ref": 2})[0]
        self.assertEqual(attempt(), 3)
        q = self.questions(bg.CONFIRM)[0]["text"]
        for want in ("'Create'", "Note", "'ci'", "30 days", "POST ok.localhost/made"):
            self.assertIn(want, q)
        self.answer("yes")
        self.assertEqual(attempt(), 0)
        self.assertEqual([x for x in t3.Site.seen if x[0] != "GET"], [("POST", "ok.localhost", "/made?x=1")])

    def test_a_yes_for_one_row_does_not_send_another_rows_hidden_value(self):
        row = ("<form method=post action=/remove><input type=hidden name=member value=%s><button>Remove</button></form>")
        self.assertEqual(self.open(row % "mallory")[0], 0)
        self.assertEqual(self.h.handle({"op": "click", "ref": 0})[0], 3)
        self.assertIn("- member: 'mallory'", self.questions(bg.CONFIRM)[0]["text"])
        self.answer("yes")
        self.assertEqual(self.open(row % "alice")[0], 0)
        self.assertEqual(self.h.handle({"op": "click", "ref": 0})[0], 3)
        self.assertEqual([x for x in t3.Site.seen if x[0] != "GET"], [])

    def test_an_edited_text_block_of_the_form_is_part_of_what_the_owner_confirms(self):
        self.assertEqual(self.open("<form method=post action=/made><div contenteditable=true aria-label=Body>first</div>"
                                   "<button>Create</button></form>")[0], 0)
        self.assertEqual(self.h.handle({"op": "click", "ref": 1})[0], 3)
        self.assertIn("- Body: 'first'", self.questions(bg.CONFIRM)[0]["text"])

    def test_a_screenshot_shows_no_input_and_no_token(self):
        red = "style='display:block;background:#f00;color:#f00;border:0;width:300px;height:40px;margin:20px'"
        code, text, _ = self.open("<div style='background:#00f;height:30px'>plain</div><input %s value=secret>"
                                  "<span style='background:#f00;color:#f00'>%s</span><textarea %s>x</textarea>"
                                  % (red, TOKEN, red))
        self.assertEqual(code, 0)
        self.assertNotIn("secret", text)
        code, text, _ = self.h.handle({"op": "screenshot"})
        self.assertEqual(code, 0, text)
        path = next(w for w in text.split() if w.endswith(".png"))
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertTrue(path.startswith(self.env["OPSCTL_STATE_DIR"]))
        self.assertIn(os.path.basename(path), self.w.progress[-1]["text"])
        seen = pixels(path)
        self.assertIn((0, 0, 255), seen)
        self.assertEqual([p for p in seen if p[0] > 200 and p[1] < 60 and p[2] < 60], [])
        self.assertEqual(self.h.chrome.ops("document.querySelectorAll('[popover]').length"), 0)

    def test_tokens_are_found_where_github_shows_them(self):
        self.open("<p>%s</p><input readonly value='%s'><clipboard-copy value='%s'></clipboard-copy>" % ((TOKEN,) * 3))
        self.assertEqual(self.h.chrome.ops("ops.tokens()"), [TOKEN])


def pixels(path):
    """The set of colours of an 8-bit RGB or RGBA PNG."""
    with open(path, "rb") as f:
        data = f.read()[8:]
    idat = b""
    while data:
        n, kind = struct.unpack(">I4s", data[:8])
        body, data = data[8:8 + n], data[12 + n:]
        if kind == b"IHDR":
            width, height, _, colour = struct.unpack(">IIBB", body[:10])
        elif kind == b"IDAT":
            idat += body
    raw, bpp = zlib.decompress(idat), {2: 3, 6: 4}[colour]
    stride, out, prev = width * bpp, set(), bytearray(width * bpp)
    for y in range(height):
        at = y * (stride + 1)
        how, line = raw[at], bytearray(raw[at + 1:at + 1 + stride])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b, c = prev[i], prev[i - bpp] if i >= bpp else 0
            if how == 4:
                p = a + b - c
                a = min((a, b, c), key=lambda v: abs(p - v))
            line[i] = (line[i] + (0, a, b, (a + b) // 2, a)[how]) & 255
        out.update(zip(line[0::bpp], line[1::bpp], line[2::bpp]))
        prev = line
    return out


if __name__ == "__main__":
    unittest.main()
