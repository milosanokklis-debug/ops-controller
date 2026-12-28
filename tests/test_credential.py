"""Hub v3.110: `opsctl credential-receive` takes one credential the owner sealed on the site; the value is tried, stored
when it works, and is in no argv, env, log, note or hub body. Every value here is made up."""
import base64
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from opsctl import attachments, cli, config, lane_mcp, settings
from opsctl.hub import HubError
from opsctl.setup import CLIENT_VERSION
from tests.fake_mcp import KEY, FakeMcp
from tests.fakes import FakeHandle
from tests.test_connections_report import Case as ListenerCase

try:
    from opsctl import credential
except ImportError:  # red: the module does not exist yet
    credential = None

ID, SECRET, WRONG = "made-up-id.access", "made-up-secret-91c2", "made-up-wrong-44d0"
PUBLIC = "B" + "A" * 86 + "="
# Stands in for the ops-hub client: "sealed" is base64 of [value, command, device, name].
FAKE_CLIENT = """#!%s
import base64, json, sys
assert sys.argv[1:] == ["sealed-receive"]
print("%s", flush=True)
d = json.load(sys.stdin)
value, *facts = json.loads(base64.b64decode(d["sealed"]))
if facts != [d["command"], d["device"], d["name"]]:
    sys.exit("the sealed text does not open")
print(json.dumps(value))
""" % (sys.executable, PUBLIC)
# Stands in for secret-tool: one file per account.
FAKE_KEYRING = """#!%s
import os, sys
path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "keyring-" + sys.argv[-1])
if sys.argv[1] == "store":
    if os.path.exists(path + "-locked"):
        os.remove(path + "-locked")
        sys.exit(1)
    open(path, "w").write(sys.stdin.read())
elif os.path.exists(path):
    sys.stdout.write(open(path).read())
else:
    sys.exit(1)
""" % sys.executable


def sealed(value, command="c1", device="d1", name="planner-access"):
    return base64.b64encode(json.dumps([value, command, device, name]).encode()).decode()


class FakeHub:
    def __init__(self, answers=(), key_error=None):
        self.answers, self.key_error, self.sent, self.results, self.reports = list(answers), key_error, [], [], []

    def credential_key(self, cid, public_key):
        if self.key_error:
            raise self.key_error
        self.sent.append((cid, public_key))

    def credential_take(self, cid):
        a = self.answers.pop(0) if self.answers else HubError("over", 409)
        if isinstance(a, Exception):
            raise a
        return a

    def credential_result(self, cid, ok, note):
        self.results.append((cid, ok, note))

    def report_connections(self, items, command_id=None, source=None):
        self.reports.append(items)


class Site:
    """The website behind Cloudflare Access: a wrong token is sent to a login page, the right one gets the route's 400."""

    def __init__(self, status=400):
        site = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                ok = (self.headers["CF-Access-Client-Id"], self.headers["CF-Access-Client-Secret"]) == (ID, SECRET)
                site.paths.append(self.path)
                self.send_response(site.status if ok else 302)
                if not ok:
                    self.send_header("Location", "https://login.example/")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        self.status, self.paths = status, []
        self.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = "http://127.0.0.1:%d" % self.srv.server_port

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class ChildCase(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(credential, "opsctl.credential is missing")
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        for name, text in (("ops-hub", FAKE_CLIENT), ("secret-tool", FAKE_KEYRING), ("claude", "#!/bin/sh\nexit 1\n")):
            path = os.path.join(self.dir, name)
            with open(path, "w") as f:
                f.write(text)
            os.chmod(path, stat.S_IRWXU)
        self.site = Site()
        self.addCleanup(self.site.close)
        self.env = {"PATH": self.dir + ":/usr/bin:/bin", "HOME": self.dir, "OPSCTL_STATE_DIR": os.path.join(self.dir, "state"),
                    "OPS_PLANNER_URL": self.site.url}
        os.makedirs(self.env["OPSCTL_STATE_DIR"])
        settings.save(self.env, lane="hub")
        self.started = started = []
        real = subprocess.Popen

        class Popen(real):
            def __init__(self, argv, *a, **kw):
                started.append("%r %r" % (argv, kw.get("env")))
                super().__init__(argv, *a, **kw)

        for p in (mock.patch.object(credential, "POLL", 0), mock.patch.object(subprocess, "Popen", Popen),
                  mock.patch.dict(os.environ, {"PATH": self.env["PATH"]})):
            p.start()
            self.addCleanup(p.stop)

    def go(self, hub, name="planner-access"):
        err, reports = io.StringIO(), []
        rc = credential.main(["--command", "c1", "--device", "d1", "--name", name], env=self.env, hub=hub, err=err,
                             report=lambda argv, env: reports.append(argv))
        seen = err.getvalue() + json.dumps(hub.sent + hub.results) + "".join(self.started)
        for value in (SECRET, WRONG, KEY, "wrong-key-77aa"):
            self.assertNotIn(value, seen)
        return rc, reports

    def stored(self):
        return attachments.creds(self.env)


def pair(secret=SECRET):
    return json.dumps({"client_id": ID, "client_secret": secret})


class PlannerTest(ChildCase):
    def test_a_good_token_is_stored_and_reported(self):
        hub = FakeHub([None, HubError("busy", 503), sealed(pair())])
        self.assertEqual(self.go(hub), (0, [["--report"]]))
        self.assertEqual(hub.sent, [("c1", PUBLIC)])
        self.assertEqual([r[:2] for r in hub.results], [("c1", True)])
        self.assertEqual(self.stored(), (ID, SECRET))

    def test_a_refused_token_is_not_stored(self):
        hub = FakeHub([sealed(pair(WRONG))])
        self.assertEqual(self.go(hub), (1, []))
        (_, ok, note), = hub.results
        self.assertFalse(ok)
        self.assertIn("refused", note)
        self.assertIsNone(self.stored())

    def test_a_website_that_does_not_answer_stores_nothing(self):
        self.site.status = 502
        hub = FakeHub([sealed(pair())])
        self.assertEqual(self.go(hub)[0], 1)
        self.assertIn("502", hub.results[0][2])
        self.assertIsNone(self.stored())

    def test_text_that_is_no_token_pair_reaches_nothing(self):
        for value in (SECRET, json.dumps({"client_id": ID}), json.dumps({"client_id": ID, "client_secret": SECRET + "\r\nX: y"}),
                      json.dumps([ID, SECRET])):
            hub = FakeHub([sealed(value)])
            self.assertEqual(self.go(hub)[0], 1)
            self.assertIn("not a client id and a client secret", hub.results[0][2])
        self.assertEqual(self.site.paths, [])
        self.assertIsNone(self.stored())

    def test_a_crash_tells_only_its_type(self):
        def crash(*auth):
            raise ValueError("bad value %r" % (auth,))
        with mock.patch.object(attachments, "store_creds", crash):
            hub = FakeHub([sealed(pair())])
            self.assertEqual(self.go(hub)[0], 1)
        self.assertIn("ValueError", hub.results[0][2])

    def test_a_half_stored_token_is_taken_back(self):
        self.assertIsNone(attachments.store_creds("old-id", "old-made-up"))
        open(os.path.join(self.dir, "keyring-" + attachments.SECRET_ACCOUNT + "-locked"), "w").close()
        hub = FakeHub([sealed(pair())])
        self.assertEqual(self.go(hub)[0], 1)
        self.assertFalse(hub.results[0][1])
        self.assertEqual(self.stored(), ("old-id", "old-made-up"))

    def test_a_result_the_hub_did_not_take_still_reports_the_new_state(self):
        hub = FakeHub([sealed(pair())])
        hub.credential_result = mock.Mock(side_effect=HubError("no route", 0))
        rc, reports = self.go(hub)
        self.assertEqual((rc, self.stored(), reports), (1, (ID, SECRET), [["--report"]]))

    def test_text_sealed_for_another_request_does_not_open(self):
        for other in ({"command": "c2"}, {"device": "d2"}, {"name": "hub-fake"}):
            hub = FakeHub([sealed(pair(), **other)])
            self.assertEqual(self.go(hub)[0], 1)
            self.assertIn("did not open", hub.results[0][2])
        self.assertIsNone(self.stored())

    def test_a_cancel_on_the_hub_ends_it_and_reports_nothing(self):
        for hub in (FakeHub([None, HubError("over", 409)]), FakeHub(key_error=HubError("no route", 404))):
            self.assertEqual(self.go(hub), (1, []))
            self.assertEqual(hub.results, [])

    def test_an_ops_hub_without_the_command_is_not_available_yet(self):
        with open(os.path.join(self.dir, "ops-hub"), "w") as f:
            f.write("#!/bin/sh\necho usage >&2\nexit 2\n")
        hub = FakeHub()
        self.assertEqual(self.go(hub)[0], 1)
        self.assertIn("not available yet", hub.results[0][2])
        self.assertEqual(hub.sent, [])

    def no_key_note(self, version, ours=True):
        """The hub's note when ops-hub gives no key; ours = it is this checkout's own node_modules client."""
        here = os.path.join(self.dir, "checkout")
        os.makedirs(os.path.join(here, "node_modules", "@ops-hub", "client"))
        os.makedirs(os.path.join(here, "node_modules", ".bin"))
        with open(os.path.join(here, "node_modules", "@ops-hub", "client", "package.json"), "w") as f:
            json.dump({"version": version}, f)
        cli = os.path.join(here, "node_modules", ".bin", "ops-hub") if ours else os.path.join(self.dir, "ops-hub")
        with open(cli, "w") as f:
            f.write("#!/bin/sh\necho usage >&2\nexit 2\n")
        os.chmod(cli, stat.S_IRWXU)
        self.env["OPS_HUB_CLI"] = cli
        hub = FakeHub()
        with mock.patch.object(config, "HERE", here):
            self.assertEqual(self.go(hub)[0], 1)
        self.assertEqual(hub.sent, [])
        return hub.results[0][2]

    def test_an_old_checkout_client_is_said_to_update_itself(self):
        self.assertEqual(self.no_key_note("0.4.1"),
                         "not available yet: the ops-hub client on this device is too old; it updates itself")

    def test_a_client_outside_the_checkout_is_not_said_to_update_itself(self):
        note = self.no_key_note("0.4.1", ours=False)
        self.assertIn("opsctl does not update", note)
        self.assertIn(CLIENT_VERSION + " or later", note)
        self.assertNotIn("it updates itself", note)

    def test_a_current_client_that_gives_no_key_is_not_called_old(self):
        note = self.no_key_note(CLIENT_VERSION)
        self.assertEqual(note, "ops-hub gave no key")

    def test_a_name_this_device_takes_no_value_for_is_refused_before_any_key(self):
        for name in ("claude-login", "hub-none"):
            hub = FakeHub()
            self.assertEqual(self.go(hub, name)[0], 1)
            self.assertEqual(hub.sent, [])
        self.env["OPSCTL_KEYCHAIN"] = "off"
        hub = FakeHub()
        self.go(hub)
        self.assertEqual((hub.sent, hub.results[0][1]), ([], False))


class KeyServerTest(ChildCase):
    def test_a_lane_servers_key_is_tried_then_saved(self):
        s = FakeMcp("key")
        self.addCleanup(s.close)
        with mock.patch.object(lane_mcp, "check_url", lambda u: u):
            lane_mcp.attach(self.env, "fake", s.url)
        hub = FakeHub([sealed("wrong-key-77aa", name="hub-fake")])
        self.assertEqual(self.go(hub, "hub-fake"), (1, []))
        self.assertIn("refused", hub.results[0][2])
        self.assertEqual(lane_mcp.key_state(self.env, "hub-fake")[0], "expired")
        hub = FakeHub([sealed(KEY, name="hub-fake")])
        self.assertEqual(self.go(hub, "hub-fake"), (0, [["--report"]]))
        self.assertEqual(lane_mcp.key_state(self.env, "hub-fake")[0], "connected")


class ListenerTest(ListenerCase):
    def test_the_command_starts_its_child_and_is_no_claude_sign_in(self):
        c = self.w.create_commands(["d1"], kind="credential")[0]
        self.w.commands[0]["connection"] = "planner-access"
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=501), FakeHandle(rc=0))
        self.run_for(180)
        argvs = [x.argv for x, _ in self.launcher.launched if "credential-receive" in x.argv]
        self.assertEqual([a[a.index("credential-receive"):] for a in argvs],
                         [["credential-receive", "--command", c["id"], "--device", "d1", "--name", "planner-access"]])
        self.assertIsNone(self.L.login_handle)
        self.assertEqual(len(self.reports()), 1)

    def test_the_cli_knows_the_command(self):
        with mock.patch("sys.stderr", io.StringIO()) as err, self.assertRaises(SystemExit):
            cli.main(["credential-receive"])
        self.assertIn("--command", err.getvalue())


if __name__ == "__main__":
    unittest.main()
