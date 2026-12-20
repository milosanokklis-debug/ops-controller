"""Job attachments: the listener fetches them from the website into $STATE/attachments/<job>/ before an agent starts."""
import hashlib
import io
import json
import os
import subprocess
import threading
import unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer

from opsctl import agents, attachments, cleaner, cli, jobcli, listener, workspace
from tests.fakes import git
from tests.test_listener import Case as ListenerCase, FakeHandle
from tests.test_workspace import Case as WorkspaceCase, FakeGitHub

CID, SECRET = "client-id-1.access", "dummy-secret-do-not-leak"
PNG = b"\x89PNG fake bytes"
A_ID, B_ID = "a" * 32, "b" * 32
FOOTER = "Attachments (the listener saves them under $OPSCTL_ATTACHMENTS): shot.png (%s)" % A_ID


def sha(b):
    return hashlib.sha256(b).hexdigest()


class Site:
    """A fake website: files {id: (name, bytes)}, mode 'ok' | 'redirect' | 'down'."""

    def __init__(self):
        self.files, self.mode, self.seen, self.sha_override = {}, "ok", [], {}
        site = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                site.seen.append((self.path, self.headers.get("CF-Access-Client-Id"),
                                  self.headers.get("CF-Access-Client-Secret")))
                if site.mode == "redirect":
                    self.send_response(302)
                    self.send_header("Location", "/login")
                    self.end_headers()
                    return
                if site.mode == "down":
                    self.send_response(503)
                    self.end_headers()
                    return
                path = self.path.split("?")[0]
                if path in ("/api/ops/job-attachments", "/api/ops/console-attachments"):
                    body = json.dumps([{"id": i, "name": n, "mime": "image/png", "size": len(b),
                                        "sha256": site.sha_override.get(i, sha(b))}
                                       for i, (n, b) in site.files.items()]).encode()
                else:
                    f = site.files.get(path.rsplit("/", 1)[1])
                    if not f:
                        self.send_response(404)
                        self.end_headers()
                        return
                    body = f[1]
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def stop(self):
        self.srv.shutdown()
        self.srv.server_close()


def secret_tool(calls=None, have=True):
    def run(argv, **kw):
        if calls is not None:
            calls.append((argv, kw.get("input")))
        if argv[1] == "lookup":
            v = {"planner-access-client-id": CID, "planner-access-client-secret": SECRET}[argv[-1]]
            return subprocess.CompletedProcess(argv, 0 if have else 1, v + "\n" if have else "", "")
        return subprocess.CompletedProcess(argv, 0, "", "")
    return run


class Base:
    def start_site(self):
        self.site = Site()
        self.site.files = {A_ID: ("shot.png", PNG)}
        self.addCleanup(self.site.stop)
        self.env = {"PATH": "/bin", "OPS_PLANNER_URL": self.site.url}


class FetchTest(Base, WorkspaceCase):
    def setUp(self):
        super().setUp()
        self.start_site()
        self.notes = []
        hub = type("H", (), {"progress": lambda s, jid, text, **k: self.notes.append(text)})()
        self.P.attach = attachments.Fetcher(self.env, {"lane": "hub"}, hub=hub, run=secret_tool())

    def folder(self):
        return os.path.join(self.sd, "attachments", "j1")

    def test_qualifier_then_builder_get_the_file(self):
        job = self.job(prompt=FOOTER)
        for role in ("qualifier", "builder"):
            cwd, overlay = self.P(job, role)
            self.assertEqual(overlay["OPSCTL_ATTACHMENTS"], self.folder())
            p = os.path.join(self.folder(), "shot.png")
            self.assertEqual(Path(p).read_bytes(), PNG)
            self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(self.folder()).st_mode & 0o777, 0o700)
        self.assertEqual(listener._add_dirs(cwd, overlay)[-1], self.folder())
        self.assertIn((("/api/ops/job-attachments?job=j1&lane=hub"), CID, SECRET), self.site.seen)
        self.assertEqual(subprocess.run(["git", "status", "--porcelain"], cwd=cwd, capture_output=True,
                                        text=True).stdout, "")
        self.assertEqual(self.notes, [])
        e = agents.env({"PATH": "/bin", "HOME": "/h"}, "builder", "j1", self.sd)
        self.assertNotIn(SECRET, json.dumps(e))
        self.assertNotIn(SECRET, " ".join(agents.command("builder", {}, cwd, session_id="11111111-1111-4111-8111-111111111111",
                                                         add_dirs=listener._add_dirs(cwd, overlay)).argv))

    def test_site_down_still_prepares_with_a_note(self):
        self.site.mode = "down"
        cwd, overlay = self.P(self.job(prompt=FOOTER), "builder")
        self.assertTrue(os.path.isdir(overlay["OPSCTL_ATTACHMENTS"]))
        self.assertEqual(os.listdir(overlay["OPSCTL_ATTACHMENTS"]), [])
        self.assertEqual(len(self.notes), 1)
        self.assertIn("opsctl job attachments", self.notes[0])

    def test_no_footer_no_note(self):
        self.site.mode = "down"
        self.P(self.job(), "qualifier")
        self.assertEqual(self.notes, [])

    def test_unconfigured_is_soft(self):
        self.P.attach = attachments.Fetcher({"PATH": "/bin"}, {}, run=secret_tool())
        _, overlay = self.P(self.job(prompt=FOOTER), "qualifier")
        self.assertEqual(os.listdir(overlay["OPSCTL_ATTACHMENTS"]), [])
        self.assertEqual(self.site.seen, [])

    def test_sha_mismatch_drops_the_file(self):
        self.site.sha_override[A_ID] = "0" * 64
        self.P(self.job(), "qualifier")
        self.assertEqual(os.listdir(self.folder()), [])

    def test_names_are_sanitized_and_deduplicated(self):
        self.site.files = {A_ID: ("../../evil.png", PNG), B_ID: ("evil.png", b"two")}
        self.P(self.job(), "qualifier")
        self.assertEqual(sorted(os.listdir(self.folder())), ["evil (2).png", "evil.png"])
        self.assertEqual([attachments.clean_name(n) for n in ("", "..", ".hidden", "a\x00b\\c")], ["file", "file", "hidden", "abc"])

    def test_redirect_is_not_followed(self):
        self.site.mode = "redirect"
        self.P(self.job(prompt=FOOTER), "qualifier")
        self.assertEqual([s[0] for s in self.site.seen], ["/api/ops/job-attachments?job=j1&lane=hub"])
        self.assertEqual(len(self.notes), 1)

    def test_no_keyring_entry_is_soft(self):
        self.P.attach = attachments.Fetcher(self.env, {"lane": "hub"}, run=secret_tool(have=False))
        self.P(self.job(prompt=FOOTER), "qualifier")
        self.assertEqual(self.site.seen, [])

    def test_both_requests_carry_the_lane(self):
        self.P(self.job(), "qualifier")
        self.assertEqual([s[0] for s in self.site.seen],
                         ["/api/ops/job-attachments?job=j1&lane=hub", "/api/ops/job-attachments/%s?job=j1&lane=hub" % A_ID])

    def test_no_lane_in_the_settings_asks_nothing(self):
        self.P.attach = attachments.Fetcher(self.env, {}, run=secret_tool())
        self.P(self.job(prompt=FOOTER), "qualifier")
        self.assertEqual(self.site.seen, [])
        self.assertEqual(attachments.run_fetch("j1", self.folder(), self.env, {}, secret_tool()), ([], "no lane in the settings"))

    def test_fetch_console_saves_a_message_file(self):
        folder = os.path.join(self.sd, "console-attachments", "hub", "7")
        os.makedirs(folder)
        paths, err = attachments.fetch_console(self.site.url, "hub", 7, folder, (CID, SECRET))
        p = os.path.join(folder, "shot.png")
        self.assertEqual((paths, err), ([p], None))
        self.assertEqual(Path(p).read_bytes(), PNG)
        self.assertEqual(os.stat(p).st_mode & 0o777, 0o600)
        self.assertEqual([s[0] for s in self.site.seen],
                         ["/api/ops/console-attachments?lane=hub&seq=7", "/api/ops/console-attachments/%s?lane=hub&seq=7" % A_ID])

    def test_fetch_console_sha_mismatch_saves_nothing(self):
        folder = os.path.join(self.sd, "console-attachments", "hub", "7")
        os.makedirs(folder)
        self.site.sha_override[A_ID] = "0" * 64
        self.assertEqual(attachments.fetch_console(self.site.url, "hub", 7, folder, (CID, SECRET)), ([], None))
        self.assertEqual(os.listdir(folder), [])

    def test_job_attachments_command(self):
        os.makedirs(self.sd, exist_ok=True)
        settings = os.path.join(self.sd, "settings.json")
        Path(settings).write_text(json.dumps({"lane": "hub"}))
        env = dict(self.env, OPSCTL_JOB_ID="j1", OPSCTL_ROLE="builder", OPSCTL_STATE_DIR=self.sd, OPSCTL_SETTINGS=settings)
        out = io.StringIO()
        real = attachments.creds
        attachments.creds = lambda e, run=None: (CID, SECRET)
        self.addCleanup(setattr, attachments, "creds", real)
        self.assertEqual(jobcli.main(["attachments"], env=env, hub=object(), out=out), 0)
        self.assertEqual(out.getvalue().strip(), os.path.join(self.folder(), "shot.png"))
        out = io.StringIO()
        self.assertEqual(jobcli.main(["attachments"], env={"PATH": "/bin"}, hub=object(), out=out), 2)

    def test_cleaner_removes_a_final_jobs_folder(self):
        self.P(self.job(), "qualifier")
        self.P(self.job(id="j2"), "qualifier")
        c = cleaner.Cleaner(None, self.sd, self.root, 0, io.StringIO(), "/nope")
        c.attachments_pass([{"id": "j1", "state": "done"}, {"id": "j2", "state": "building"}])
        self.assertEqual(os.listdir(os.path.join(self.sd, "attachments")), ["j2"])

    def test_cleaner_removes_console_attachment_folders_older_than_7_days(self):
        root = os.path.join(self.sd, "console-attachments", "hub")
        for seq, age_days in (("7", 8), ("9", 1)):
            d = os.path.join(root, seq)
            os.makedirs(d)
            Path(d, "shot.png").write_bytes(PNG)
            t = 1_800_000_000 - age_days * 86400
            os.utime(os.path.join(d, "shot.png"), (t, t))
            os.utime(d, (t, t))
        c = cleaner.Cleaner(None, self.sd, self.root, 1_800_000_000, io.StringIO(), "/nope")
        c.console_attachments_pass()
        self.assertEqual(os.listdir(root), ["9"])


class PlannerUrlTest(unittest.TestCase):
    def test_look_alike_and_userinfo_urls_get_no_secret(self):
        for u in ("http://127.0.0.1.evil.com", "http://127.0.0.1@evil.com/", "https://user@evil.com"):
            with self.subTest(u=u):
                self.assertEqual(attachments.planner_url({"OPS_PLANNER_URL": u}, {}), "")
                self.assertEqual(attachments.planner_url({}, {"planner_url": u}), "")

    def test_https_and_loopback_urls_are_kept_without_trailing_slash(self):
        for u in ("http://127.0.0.1:8787", "http://127.0.0.1:8787/path", "https://planner.example.com"):
            with self.subTest(u=u):
                self.assertEqual(attachments.planner_url({"OPS_PLANNER_URL": u + "/"}, {}), u)
                self.assertEqual(attachments.planner_url({}, {"planner_url": u}), u)


class PlannerTokenTest(unittest.TestCase):
    def test_stores_from_stdin_without_printing_or_argv(self):
        calls, out = [], io.StringIO()
        real = attachments.store_creds.__defaults__
        attachments.store_creds.__defaults__ = (secret_tool(calls),)
        self.addCleanup(setattr, attachments.store_creds, "__defaults__", real)

        class In(io.StringIO):
            def isatty(self):
                return False
        self.assertEqual(cli.planner_token_set(In(CID + "\n" + SECRET + "\n"), out), 0)
        self.assertNotIn(SECRET, out.getvalue())
        self.assertEqual([c[1] for c in calls], [CID, SECRET])
        for argv, _ in calls:
            self.assertEqual(argv[:2], ["secret-tool", "store"])
            self.assertNotIn(SECRET, " ".join(argv))
        self.assertEqual(cli.planner_token_set(In(CID + "\n"), io.StringIO()), 2)


class ListenerTest(Base, ListenerCase):
    def test_agent_gets_the_folder_dir_and_env(self):
        self.start_site()
        self.env["HOME"] = self.tmp.name
        prep = workspace.Preparer(work_root=os.path.join(self.tmp.name, "w"), state_dir=self.sd, env={"PATH": "/bin"},
                                  github=FakeGitHub(), attach=attachments.Fetcher(self.env, {"lane": "hub"}, hub=self.hub,
                                                                                  run=secret_tool()))
        jid = self.qualifying()
        self.w.jobs[jid]["prompt"] = FOOTER
        self.L = self.make(prepare=prep)
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=105))
        self.run_for(5)
        folder = os.path.join(self.sd, "attachments", jid)
        argv, env = self.argv(), self.launcher.launched[0][1]
        self.assertEqual(env["OPSCTL_ATTACHMENTS"], folder)
        self.assertEqual(self.flag_of(argv, "--add-dir"), folder)
        self.assertTrue(os.path.exists(os.path.join(folder, "shot.png")))
        self.assertNotIn(SECRET, json.dumps(env) + " ".join(argv))
