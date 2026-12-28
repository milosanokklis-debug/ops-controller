"""user-setup step 2: `opsctl setup` / install.sh sets up one OS user (full or --user-only), idempotently, all under
that user's home except linger. Fake tools (tests/fake_tools.py) and temp HOMEs; nothing real is touched."""
import hashlib
import io
import json
import os
import platform
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

from opsctl.setup import AUTOCOMPACT_MODELS, AUTOCOMPACT_WINDOW, CLIENT_TAG
from tests import fake_tools
from tests.test_kit import KIT_VERSION

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNITS = ("opsctl-listen.service", "opsctl-watchdog.service", "opsctl-watchdog.timer", "opsctl-clean.service",
         "opsctl-clean.timer", "opsctl-update.service", "opsctl-update.timer", "opsctl-sweep.service")
STEPS = ("[prereqs]", "[checkout]", "[client]", "[agents]", "[plugins]", "[claude]", "[claude-settings]", "[claude-token]",
         "[github]", "[tools]", "[settings]", "[secrets]", "[migrate]", "[units]", "[linger]", "[device]")
OLD_STEPS = ("[kit]", "[kit-setup]")


def host():
    return re.sub(r"[^a-z0-9-]+", "-", socket.gethostname().split(".")[0].lower()).strip("-")


def snapshot(home):
    """Every file under home (but the fakes' own state): path -> (bytes, mtime, mode)."""
    out = {}
    for d, dirs, files in os.walk(home):
        dirs[:] = [x for x in dirs if x != ".fake"]
        for n in files:
            p = os.path.join(d, n)
            st = os.stat(p)
            with open(p, "rb") as f:
                out[p] = (f.read(), st.st_mtime_ns, stat.S_IMODE(st.st_mode))
    return out


class Box:
    """One OS user: a temp HOME, the fake tools first on PATH, a shared call log."""

    def __init__(self, root, user, log, hub_on_path=True, isolated=False):
        self.home = os.path.join(root, user)
        os.makedirs(self.home)
        self.bin = fake_tools.make_bin(os.path.join(root, "bin-" + user))
        if not hub_on_path:
            os.remove(os.path.join(self.bin, "ops-hub"))
        self.user, self.log = user, log
        path = self.bin + os.pathsep + "/usr/bin:/bin"
        if isolated:  # only the fakes and what bin/opsctl needs: no host docker or cloudflared
            for t in ("python3", "bash", "sh", "dirname"):
                os.symlink(shutil.which(t), os.path.join(self.bin, t))
            path = self.bin
        self.env = {"HOME": self.home, "USER": user, "PATH": path, "FAKE_LOG": log, "LANG": "C.UTF-8"}
        if not hub_on_path:
            self.env["OPS_HUB_CLI"] = os.path.join(root, "no-such-ops-hub")

    def fake(self, name, text):
        os.makedirs(os.path.join(self.home, ".fake"), exist_ok=True)
        with open(os.path.join(self.home, ".fake", name), "w") as f:
            f.write(text)

    def sign_in(self, email):
        """What the owner's printed sign-in commands leave behind (Claude login + token, gh login)."""
        with open(os.path.join(self.home, ".claude.json"), "w") as f:
            json.dump({"oauthAccount": {"emailAddress": email}}, f)
        self.fake("claude_token", "sk-ant-oat01-FAKE-%s" % self.user)
        self.fake("gh_user", self.user + "-gh")

    def register(self, device_id):
        d = os.path.join(self.home, ".config", "ops-hub")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "config.json"), "w") as f:
            json.dump({"device_id": device_id, "url": "https://hub.example"}, f)

    def run(self, *args, script="opsctl", **env):
        argv = ([os.path.join(ROOT, "install.sh")] if script == "install" else
                [os.path.join(ROOT, "bin", "opsctl"), "setup"]) + list(args)
        return subprocess.run(["bash"] + argv, cwd=self.home, env=dict(self.env, **env), capture_output=True,
                              text=True, timeout=120)

    def read(self, *parts):
        with open(os.path.join(self.home, *parts)) as f:
            return f.read()


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.log = os.path.join(self.root, "calls.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def box(self, user="alice", **kw):
        return Box(self.root, user, self.log, **kw)

    def calls(self):
        return fake_tools.calls(self.log)

    def assert_no_kit(self, out):
        """AC-4.1: the plan clones nothing and runs no other repo's setup.sh (the kit's plugins come through
        `claude plugin`, the plugins step)."""
        for step in OLD_STEPS:
            self.assertNotIn(step, out)
        for bad in ("setup.sh", "repo clone", "git clone"):
            self.assertNotIn(bad, out)

    def ok(self, p):
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout

    def markets(self, b, *names):
        fake_tools.set_markets(b.home, {n: fake_tools.ALL_SOURCES[n] for n in names or fake_tools.ALL_SOURCES})


class DryRunTest(Case):
    def test_AC_2_1_full_dry_run_is_a_per_user_plan(self):
        b = self.box(hub_on_path=False)
        out = self.ok(b.run("--lane", "personal", "--dry-run", script="install"))
        for step in STEPS:
            self.assertIn(step, out)
        self.assertIn("mode full", out)
        self.assertIn("lane personal", out)
        self.assertIn(CLIENT_TAG, out)
        for want in ("/login", "claude setup-token", "gh auth login", "ops-hub keygen", "loginctl enable-linger alice"):
            self.assertIn(want, out)
        self.assert_no_kit(out)
        writes = re.findall(r"would write: (\S+)", out)
        self.assertTrue(writes)
        for w in writes:
            self.assertTrue(w.startswith(b.home + os.sep), w)
        for line in out.splitlines():  # every path a planned command names is this user's: home or own checkout
            if "would run:" in line and "[linger]" not in line:
                for path in re.findall(r"(?<![\w.-])/[^\s'\"]+", line):
                    self.assertTrue(path.startswith(b.home + os.sep) or path.startswith(ROOT), line)
                    if path.startswith(ROOT):
                        self.assertEqual(os.stat(ROOT).st_uid, os.getuid())
        for line in out.splitlines():  # nothing system-wide but linger
            if re.search(r"\bsudo\b|/etc/|/usr/|/opt/|/var/", line):
                self.assertIn("[linger]", line)
        self.assertEqual(os.listdir(b.home), [])
        self.assertEqual(fake_tools.changing(self.calls()), [])

    def test_AC_2_2_user_only_dry_run_checks_machine_prereqs_only(self):
        b = self.box(isolated=True)
        out = self.ok(b.run("--user-only", "--lane", "work", "--dry-run", script="install"))
        self.assertIn("mode user-only", out)
        self.assertIn("lane work", out)
        self.assertRegex(out, r"\[prereqs\] check: docker cloudflared not found")
        prereqs = [line for line in out.splitlines() if line.startswith("[prereqs]")]
        for line in prereqs:
            self.assertNotRegex(line, r"\bsudo\b|apt|install ")
        for step in ("[claude]", "[github]", "[tools]", "[settings]", "[units]", "[device]"):
            self.assertIn(step, out)
        self.assertIn("ops-hub keygen", out)
        self.assert_no_kit(out)
        self.assertEqual(os.listdir(b.home), [])
        self.assertEqual(fake_tools.changing(self.calls()), [])


class SetupTest(Case):
    def test_AC_2_3_full_setup_writes_this_users_files_and_prints_sign_ins(self):
        b = self.box()
        out = self.ok(b.run("--lane", "personal"))
        s = json.loads(b.read(".config", "opsctl", "settings.json"))
        self.assertEqual(s["lane"], "personal")
        units = os.path.join(b.home, ".config", "systemd", "user")
        for u in UNITS:
            text = b.read(".config", "systemd", "user", u)
            self.assertNotIn("@OPSCTL@", text)
            self.assertNotIn("@PATH@", text)
        self.assertIn("ExecStart=%s listen" % os.path.join(ROOT, "bin", "opsctl"),
                      b.read(".config", "systemd", "user", "opsctl-listen.service"))
        self.assertTrue(os.path.isdir(units))
        self.assertTrue(os.path.exists(os.path.join(b.home, ".config", "ops-hub", "device-key")))
        dev = json.loads(b.read(".config", "opsctl", "device.json"))
        self.assertEqual(dev["name"], "alice@" + host())
        self.assertEqual(dev["lane"], "personal")
        self.assertTrue(dev["public_key"].startswith("PUB"))
        ops = os.path.join(b.home, ".config", "ops")
        self.assertEqual(stat.S_IMODE(os.stat(ops).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(ops, "secrets.env")).st_mode), 0o600)
        self.assertEqual(b.read(".config", "ops", "secrets.env"), "")
        self.assertFalse(os.path.exists(os.path.join(b.home, "code")), "setup clones nothing")
        for want in ("/login", "claude setup-token", "secret-tool store --label=claude service claude-code account "
                     "oauth-token", "gh auth login", "ops-hub set-device", dev["public_key"], "alice@" + host()):
            self.assertIn(want, out)
        cs = self.calls()
        self.assertFalse([c for c in cs if c[0] == "setup.sh"], cs)
        self.assertIn(["claude", "alice", "plugin", "install", "kit-code@agent-kit", "--scope", "user"], cs)
        self.assertTrue(any(c[0] == "systemctl" and "enable" in c for c in cs))
        self.assertTrue(any(c[0] == "loginctl" and "enable-linger" in c for c in cs))

    def test_installed_listener_unit_never_gives_up_at_boot(self):
        b = self.box()
        self.ok(b.run("--lane", "personal"))
        text = b.read(".config", "systemd", "user", "opsctl-listen.service")
        unit = text.split("[Service]")[0]
        self.assertIn("StartLimitIntervalSec=0", unit.splitlines())
        self.assertIn("Restart=always", text.splitlines())

    def test_AC_2_3_no_token_value_is_printed(self):
        b = self.box()
        b.sign_in("alice@example.com")
        out = self.ok(b.run("--lane", "personal"))
        self.assertNotIn("sk-ant-oat01-FAKE", out)
        self.assertNotIn("gho_FAKE", out)
        self.assertIn("alice@example.com", out)
        self.assertIn("alice-gh", out)

    def test_AC_2_4_rerun_changes_nothing(self):
        b = self.box()
        b.sign_in("alice@example.com")
        self.ok(b.run("--lane", "personal"))
        b.register("dev-alice")
        before = snapshot(b.home)
        n = len(self.calls())
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(fake_tools.changing(self.calls()[n:]), [])
        self.assertEqual(snapshot(b.home), before)
        for step in STEPS:
            lines = [line for line in out.splitlines() if line.startswith(step + " ")]
            self.assertTrue(any(" ok: " in line for line in lines), step)
            for line in lines:
                self.assertNotRegex(line, r"\b(run|wrote|next):", line)
        self.assertNotIn("next:", out)

    def test_no_pull_leaves_the_checkout(self):
        b = self.box()
        b.sign_in("alice@example.com")
        n = len(self.calls())
        out = self.ok(b.run("--lane", "personal", "--no-pull"))
        self.assertIn("--no-pull", out)
        self.assertFalse([c for c in self.calls()[n:] if c[0] == "git" and "pull" in c], self.calls()[n:])

    def test_AC_2_5_two_users_on_one_host_are_two_devices(self):
        a, b = self.box("alice"), self.box("bob")
        a.sign_in("alice@example.com")
        b.sign_in("bob@example.com")
        self.ok(a.run("--lane", "personal"))
        out = self.ok(b.run("--user-only", "--lane", "work"))
        self.assertIn("mode user-only", out)
        self.assertEqual(json.loads(a.read(".config", "opsctl", "settings.json"))["lane"], "personal")
        self.assertEqual(json.loads(b.read(".config", "opsctl", "settings.json"))["lane"], "work")
        da = json.loads(a.read(".config", "opsctl", "device.json"))
        db = json.loads(b.read(".config", "opsctl", "device.json"))
        self.assertEqual((da["name"], db["name"]), ("alice@" + host(), "bob@" + host()))
        self.assertNotEqual(da["public_key"], db["public_key"])
        for x in (a, b):
            self.assertTrue(os.path.exists(os.path.join(x.home, ".config", "ops-hub", "device-key")))
            self.assertTrue(os.path.exists(os.path.join(x.home, ".config", "systemd", "user", UNITS[0])))
            self.assertTrue(os.path.exists(os.path.join(x.home, ".config", "ops", "secrets.env")))
        self.assertIn("alice-gh", a.read(".config", "opsctl", "settings.json"))
        self.assertIn("bob-gh", b.read(".config", "opsctl", "settings.json"))
        jobs = os.path.join(self.root, "jobs.json")
        with open(jobs, "w") as f:
            json.dump([{"id": "jp", "flow": "v3", "lane": "personal", "state": "approved"},
                       {"id": "jw", "flow": "v3", "lane": "work", "state": "approved"}], f)
        for x, mine, other in ((a, "jp", "jw"), (b, "jw", "jp")):
            x.register("dev-" + x.user)
            p = subprocess.run(["bash", os.path.join(ROOT, "bin", "opsctl"), "listen", "--dry-run"], cwd=x.home,
                               env=dict(x.env, FAKE_JOBS=jobs), capture_output=True, text=True, timeout=60)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn("%s: would start builder" % mine, p.stdout)
            self.assertNotIn("%s: would start" % other, p.stdout)

    def test_AC_2_6_registered_lane_is_not_changed(self):
        b = self.box()
        self.ok(b.run("--lane", "personal"))
        b.register("dev-alice")
        before = b.read(".config", "opsctl", "settings.json")
        p = b.run("--lane", "work")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("personal", p.stdout + p.stderr)
        self.assertEqual(b.read(".config", "opsctl", "settings.json"), before)

    def test_AC_2_7_lane_required(self):
        b = self.box()
        for args in ([], ["--lane", "bogus"]):
            p = b.run("--dry-run", *args, script="install")
            self.assertEqual(p.returncode, 2, args)
            p = b.run("--dry-run", *args)
            self.assertEqual(p.returncode, 2, args)

    def test_AC_2_7_bad_github_map_is_refused_before_any_change(self):
        b = self.box()
        for bad in ("me/*=not a login!", "no-slash=alice", "me/*="):
            p = b.run("--lane", "personal", "--github", bad)
            self.assertEqual(p.returncode, 2, bad + p.stdout + p.stderr)
            self.assertNotIn("Traceback", p.stderr)
            self.assertEqual(fake_tools.changing(self.calls()), [], bad)
            self.assertEqual(os.listdir(b.home), [], bad)

    def test_AC_2_8_existing_secrets_file_is_left_alone(self):
        b = self.box()
        d = os.path.join(b.home, ".config", "ops")
        os.makedirs(d, mode=0o700)
        p = os.path.join(d, "secrets.env")
        with open(p, "w") as f:
            f.write("X=1\n")
        os.chmod(p, 0o640)
        st = os.stat(p)
        self.ok(b.run("--lane", "personal"))
        with open(p) as f:
            self.assertEqual(f.read(), "X=1\n")
        self.assertEqual(os.stat(p).st_mtime_ns, st.st_mtime_ns)
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o640)


def tree_hash(d, skip=None):
    """Every path, mode and byte under d (.git included), but the subtree skip."""
    import hashlib
    h = hashlib.sha256()
    for root, dirs, files in os.walk(d):  # top-down, so the skip prunes the walk
        dirs[:] = sorted(x for x in dirs if os.path.join(root, x) != skip)
        for n in sorted(dirs + files):
            p = os.path.join(root, n)
            st = os.lstat(p)
            h.update(("%s %o %d\n" % (os.path.relpath(p, d), st.st_mode, st.st_mtime_ns)).encode())
            if stat.S_ISREG(st.st_mode):
                with open(p, "rb") as f:
                    h.update(f.read())
    return h.hexdigest()


class MigrateTest(Case):
    """AC-4.3: a home with the old setup (checkout inside the old kit folder, its stamps, a v1 run in state.json)."""

    def old_home(self):
        b = self.box()
        b.sign_in("alice@example.com")
        kit = fake_tools.make_old_kit(os.path.join(b.home, "code", "old-kit"))
        co = os.path.join(kit, "projects", "ops-controller")
        files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
        for rel in files.split():
            src, dst = os.path.join(ROOT, rel), os.path.join(co, rel)
            if os.path.isfile(src):
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst)
        st = os.path.join(b.home, ".local", "state", "opsctl")
        os.makedirs(st)
        with open(os.path.join(st, "setup.json"), "w") as f:
            json.dump({"kit_setup": fake_tools.SHA, "plugins": fake_tools.SHA}, f)
        with open(os.path.join(st, "state.json"), "w") as f:
            json.dump({"run": {"job": {"id": "v1-7", "title": "old job"}, "phase": "waiting on parts"},
                       "last_heartbeat_at": "2026-11-25T05:00:00Z"}, f)
        b.fake("enabled", "opsctl-listen.service opsctl-watchdog.timer opsctl-clean.timer opsctl-update.timer")
        return b, kit, co, st

    def run_in(self, b, co, *args):
        return subprocess.run(["bash", os.path.join(co, "install.sh")] + list(args), cwd=b.home, env=b.env,
                              capture_output=True, text=True, timeout=120)

    def test_AC_4_3_old_setup_is_migrated_and_the_kit_folder_left_alone(self):
        b, kit, co, st = self.old_home()
        before = tree_hash(kit, skip=co)  # the checkout in it is ops-controller's own (pulled, run)
        n = len(self.calls())
        out = self.ok(self.run_in(b, co, "--lane", "personal"))
        self.assertEqual(tree_hash(kit, skip=co), before, "the old folder is byte-identical")
        with open(os.path.join(st, "setup.json")) as f:
            stamps = json.load(f)
        self.assertNotIn("kit_setup", stamps)
        self.assertNotIn("plugins", stamps)
        with open(os.path.join(st, "state.json")) as f:
            sj = json.load(f)
        self.assertNotIn("run", sj)
        self.assertEqual(sj.get("v1_run", {}).get("job", {}).get("id"), "v1-7")
        self.assertEqual(sj.get("last_heartbeat_at"), "2026-11-25T05:00:00Z")
        migrate = [line for line in out.splitlines() if line.startswith("[migrate]")]
        self.assertEqual(len([line for line in migrate if kit in line and "no longer needed" in line]), 1, out)
        self.assertTrue(any("v1-7" in line for line in migrate), out)
        sc = [c[2:] for c in self.calls()[n:] if c[0] == "systemctl"]
        stop = sc.index(["--user", "stop", "opsctl-listen.service"])
        start = max(i for i, c in enumerate(sc) if "opsctl-listen.service" in c and
                    ("start" in c or "try-restart" in c or "restart" in c))
        self.assertLess(stop, start, sc)
        self.assertIn("active", subprocess.run(["systemctl", "--user", "is-active", "opsctl-listen.service"],
                                               env=b.env, capture_output=True, text=True).stdout)
        self.assertFalse([c for c in self.calls()[n:] if c[0] == "setup.sh"])

    def test_AC_4_3_migration_rerun_changes_nothing(self):
        b, kit, co, st = self.old_home()
        self.ok(self.run_in(b, co, "--lane", "personal"))
        b.register("dev-alice")
        self.ok(self.run_in(b, co, "--lane", "personal"))
        before = snapshot(b.home)
        n = len(self.calls())
        out = self.ok(self.run_in(b, co, "--lane", "personal"))
        self.assertEqual(snapshot(b.home), before)
        self.assertEqual(fake_tools.changing(self.calls()[n:]), [])
        self.assertNotIn(["--user", "stop", "opsctl-listen.service"],
                         [c[2:] for c in self.calls()[n:] if c[0] == "systemctl"])
        self.assertIn("setup: done: 0 changes", out)


class RestartTest(Case):
    def test_AC_4_4_new_checkout_sha_restarts_a_running_listener(self):
        b = self.box()
        b.sign_in("alice@example.com")
        self.ok(b.run("--lane", "personal"))
        b.register("dev-alice")
        self.ok(b.run("--lane", "personal"))
        n = len(self.calls())
        b.fake("head", "2" * 40)  # git pull brought new code
        self.ok(b.run("--lane", "personal"))
        sc = [c[2:] for c in self.calls()[n:] if c[0] == "systemctl"]
        self.assertIn(["--user", "try-restart", "opsctl-listen.service"], sc)
        n = len(self.calls())
        out = self.ok(b.run("--lane", "personal"))
        self.assertNotIn("try-restart", " ".join(" ".join(c) for c in self.calls()[n:]))
        self.assertIn("setup: done: 0 changes", out)


    def ready(self):
        """A set-up user whose listener runs; the stamp equals HEAD."""
        b = self.box()
        b.sign_in("alice@example.com")
        b.register("dev-alice")
        self.ok(b.run("--lane", "personal"))
        self.ok(b.run("--lane", "personal"))
        return b

    def rev(self, b, pid, sha):
        d = os.path.join(b.home, ".local", "state", "opsctl")
        with open(os.path.join(d, "listener-rev.json"), "w") as f:
            json.dump({"pid": pid, "sha": sha, "here": ROOT, "started_at": None}, f)

    def restarts(self, n):
        return [c for c in self.calls()[n:] if c[0] == "systemctl" and "try-restart" in c]

    def test_stamp_at_head_but_listener_on_an_older_sha_restarts(self):
        b = self.ready()
        self.rev(b, 4242, "0" * 40)  # the running listener started before the pull
        n = len(self.calls())
        out = self.ok(b.run("--lane", "personal"))
        self.assertTrue(self.restarts(n), out)
        self.assertIn("[units] restart: opsctl-listen runs 000000000000, HEAD is %s" % fake_tools.SHA[:12], out)
        n = len(self.calls())  # the restarted listener recorded HEAD: the next run is a no-op
        self.assertIn("setup: done: 0 changes", self.ok(b.run("--lane", "personal")))
        self.assertFalse(self.restarts(n))

    def test_stamp_at_head_no_record_and_started_before_the_head_commit_restarts(self):
        b = self.ready()
        os.remove(os.path.join(b.home, ".local", "state", "opsctl", "listener-rev.json"))
        b.fake("active_enter_mono", "1")  # started just after boot, long before the HEAD commit
        n = len(self.calls())
        out = self.ok(b.run("--lane", "personal"))
        self.assertTrue(self.restarts(n), out)
        self.assertIn("before the HEAD commit", out)

    def test_listener_at_head_is_not_restarted(self):
        b = self.ready()
        self.rev(b, 4242, fake_tools.SHA)
        b.fake("active_enter_mono", "1")  # the record of the running pid wins over the start time
        n = len(self.calls())
        out = self.ok(b.run("--lane", "personal"))
        self.assertFalse(self.restarts(n), out)
        self.assertIn("setup: done: 0 changes", out)

    def test_unknown_start_time_never_restarts(self):
        b = self.ready()
        os.remove(os.path.join(b.home, ".local", "state", "opsctl", "listener-rev.json"))
        n = len(self.calls())
        for _ in range(2):
            self.assertIn("setup: done: 0 changes", self.ok(b.run("--lane", "personal")))
        self.assertFalse(self.restarts(n))


class AcIdTest(Case):
    def test_AC_4_1_dry_runs_plan_no_kit(self):
        b = self.box(isolated=True)
        for args in (("--lane", "personal"), ("--lane", "work", "--user-only")):
            self.assert_no_kit(self.ok(b.run(*args, "--dry-run", script="install")))
        self.assertEqual(os.listdir(b.home), [])

    def test_AC_4_2_second_install_reports_zero_changes(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.register("dev-alice")
        self.ok(b.run("--lane", "personal", script="install"))
        self.assertIn("setup: done: 0 changes", self.ok(b.run("--lane", "personal", script="install")))


class MigrateSafetyTest(MigrateTest):
    def test_AC_4_3_listener_that_will_not_stop_blocks_the_migration(self):
        b, kit, co, st = self.old_home()
        b.fake("stop_fails", "1")
        with open(os.path.join(st, "state.json")) as f:
            before = f.read()
        p = self.run_in(b, co, "--lane", "personal")
        self.assertNotEqual(p.returncode, 0, p.stdout)
        with open(os.path.join(st, "state.json")) as f:
            self.assertEqual(f.read(), before, "nothing migrated while the listener runs")
        self.assertIn("stop", p.stdout)

    def test_AC_4_3_dry_run_on_an_old_home_changes_nothing(self):
        b, kit, co, st = self.old_home()
        before = snapshot(b.home)
        n = len(self.calls())
        out = self.ok(self.run_in(b, co, "--lane", "personal", "--dry-run"))
        self.assertIn("[migrate] would stop", out)
        sc = [c[2:] for c in self.calls()[n:] if c[0] == "systemctl"]
        self.assertNotIn(["--user", "stop", "opsctl-listen.service"], sc)
        after = snapshot(b.home)
        self.assertEqual({k: v for k, v in after.items() if not k.startswith(co)},
                         {k: v for k, v in before.items() if not k.startswith(co)})

    def test_AC_4_3_listener_is_started_again_after_migration(self):
        b, kit, co, st = self.old_home()
        n = len(self.calls())
        self.ok(self.run_in(b, co, "--lane", "personal"))
        sc = [c[2:] for c in self.calls()[n:] if c[0] == "systemctl"]
        stop = sc.index(["--user", "stop", "opsctl-listen.service"])
        self.assertIn(["--user", "start", "opsctl-listen.service"], sc[stop + 1:])


class RestartFailTest(Case):
    def test_AC_4_4_failed_restart_is_retried_next_time(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.register("dev-alice")
        self.ok(b.run("--lane", "personal"))
        b.fake("head", "2" * 40)
        b.fake("restart_fails", "1")
        b.run("--lane", "personal")
        os.remove(os.path.join(b.home, ".fake", "restart_fails"))
        n = len(self.calls())
        self.ok(b.run("--lane", "personal"))
        sc = [c[2:] for c in self.calls()[n:] if c[0] == "systemctl"]
        self.assertIn(["--user", "try-restart", "opsctl-listen.service"], sc)


class ClientVersionTest(unittest.TestCase):
    def test_local_client_version_is_read_only_for_this_checkouts_own_cli(self):
        import json
        import tempfile
        from opsctl import setup as S
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "node_modules", "@ops-hub", "client"))
            os.makedirs(os.path.join(d, "node_modules", ".bin"))
            cli = os.path.join(d, "node_modules", ".bin", "ops-hub")
            open(cli, "w").close()
            os.chmod(cli, 0o755)
            with open(os.path.join(d, "node_modules", "@ops-hub", "client", "package.json"), "w") as f:
                json.dump({"version": "0.4.0"}, f)
            su = S.Setup.__new__(S.Setup)
            su.here, su.env = d, {"PATH": "/usr/bin"}
            self.assertEqual(su._local_client_version(cli), "0.4.0")
            self.assertIsNone(su._local_client_version("/usr/bin/env"))  # someone else's CLI: not ours to upgrade
            self.assertNotEqual("0.4.0", S.CLIENT_VERSION)

    def test_the_pinned_client_has_every_command_opsctl_starts(self):
        """tests/client_usage.txt: the pinned version on line 1, then its `ops-hub --help`, from the release."""
        import ast
        import glob
        from opsctl import setup as S
        with open(os.path.join(ROOT, "tests", "client_usage.txt")) as f:
            version, usage = f.read().split("\n", 1)
        self.assertEqual(version, S.CLIENT_VERSION, "make tests/client_usage.txt again from the pinned release")
        used = set()
        for path in glob.glob(os.path.join(ROOT, "opsctl", "*.py")):
            with open(path) as f:
                tree = ast.parse(f.read())
            for n in ast.walk(tree):  # [cli, "command", ...] and [self.cli, "command", ...]
                if (isinstance(n, ast.List) and len(n.elts) > 1 and ast.unparse(n.elts[0]) in ("cli", "self.cli")
                        and isinstance(n.elts[1], ast.Constant)):
                    used.add(n.elts[1].value)
        self.assertLessEqual({"keygen", "call", "sealed-receive"}, used)
        self.assertEqual(used - set(re.findall(r"^\s*ops-hub (\S+)", usage, re.M)), set())

    def test_an_older_checkout_client_is_replaced_with_the_pinned_one(self):
        import tempfile
        from opsctl import setup as S
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "node_modules", "@ops-hub", "client"))
            os.makedirs(os.path.join(d, "node_modules", ".bin"))
            cli = os.path.join(d, "node_modules", ".bin", "ops-hub")
            open(cli, "w").close()
            os.chmod(cli, 0o755)
            with open(os.path.join(d, "node_modules", "@ops-hub", "client", "package.json"), "w") as f:
                json.dump({"version": "0.4.1"}, f)
            su = S.Setup.__new__(S.Setup)
            su.here, su.env, ran = d, {"PATH": "/usr/bin", "OPS_HUB_CLI": cli}, []
            su.say = lambda step, text: None
            su.run = lambda step, argv: ran.append(argv) or True
            su.client()
            self.assertEqual([a[:4] for a in ran],
                             [["gh", "release", "download", "client-v" + S.CLIENT_VERSION],
                              ["npm", "install", "--prefix", d]])
            self.assertEqual(ran[1][-1], os.path.join(d, "ops-hub-client-%s.tgz" % S.CLIENT_VERSION))
            self.assertNotEqual(S.CLIENT_VERSION, "0.4.1")


USER_KIT = [{"id": p, "scope": "user", "enabled": True, "version": fake_tools._kit_version(fake_tools.ALL_SOURCES, p)}
            for p in fake_tools.KIT]
ADD = {"agent-kit": ["plugin", "marketplace", "add", ROOT],
       "addy-agent-skills": ["plugin", "marketplace", "add", "addyosmani/agent-skills"],
       "hallmark": ["plugin", "marketplace", "add", "Nutlope/hallmark"],
       "design-plugins": ["plugin", "marketplace", "add", "0xdesign/design-plugin"]}


def install(p):
    return ["plugin", "install", p, "--scope", "user"]


KIT_UPDATE = ["plugin", "marketplace", "update", "agent-kit"]
ROOTS = [install("kit-code@agent-kit"), install("kit-design@agent-kit"), install("vercel-react-skills@agent-kit")]


class PluginsTest(Case):
    """The plugins step: the kit's code and design plugins enabled at user scope for headless Builders."""

    def plugin_calls(self, n=0):
        return [c[2:] for c in self.calls()[n:] if c[0] == "claude" and c[2:3] == ["plugin"]]

    def changes(self, n=0):
        return [c for c in self.plugin_calls(n) if c[1] in ("install", "enable", "update") or
                c[1:3] in (["marketplace", "add"], ["marketplace", "update"])]


    def enabled(self, b):
        return {p["id"] for p in json.loads(b.read(".fake", "plugins.json")) if p["scope"] == "user" and p["enabled"]}

    def test_AC_1_1_fresh_home_adds_all_marketplaces_then_installs_the_roots(self):
        b = self.box()
        b.sign_in("alice@example.com")
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(), [ADD["agent-kit"], KIT_UPDATE] + list(ADD.values())[1:] + ROOTS)
        self.assertIn("[plugins] run: claude plugin install kit-code@agent-kit --scope user", out)
        self.assertIn("[plugins] run: claude plugin install kit-design@agent-kit --scope user", out)
        self.assertEqual(self.enabled(b), set(fake_tools.KIT))
        for p in ("kit-design@agent-kit", "hallmark@hallmark", "design-and-refine@design-plugins",
                  "taste-skill@agent-kit", "vercel-react-skills@agent-kit"):
            self.assertIn(p, self.enabled(b))

    def test_AC_1_2_old_kit_home_gets_the_design_plugins_then_converges(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.fake("plugins.json", json.dumps([{"id": p, "scope": "user", "enabled": True} for p in fake_tools.CODE_KIT]))
        self.markets(b, "addy-agent-skills", "agent-kit")
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(), [ADD["hallmark"], ADD["design-plugins"], install("kit-design@agent-kit"),
                                          install("vercel-react-skills@agent-kit")])
        self.assertEqual(self.enabled(b), set(fake_tools.KIT))
        n = len(self.calls())
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(n), [], "converged")
        self.assertRegex(out, r"\[plugins\] ok: .*kit-design@agent-kit")

    def test_AC_1_3_a_disabled_design_plugin_is_enabled(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.fake("plugins.json", json.dumps([dict(p, enabled=p["id"] != "taste-skill@agent-kit") for p in USER_KIT]))
        self.markets(b)
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(), [["plugin", "enable", "taste-skill@agent-kit", "--scope", "user"]])

    def test_AC_1_4_a_missing_design_dependency_is_installed_by_name(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.fake("plugins.json", json.dumps([p for p in USER_KIT if p["id"] != "hallmark@hallmark"]))
        self.markets(b)
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(), [install("hallmark@hallmark")])

    def test_AC_1_5_the_work_lane_user_gets_the_same_plugins(self):
        b = self.box(user="work")
        b.sign_in("work@example.com")
        self.ok(b.run("--lane", "work"))
        self.assertEqual(self.enabled(b), set(fake_tools.KIT))

    def test_AC_4_2_enabled_at_user_scope_is_ok_and_changes_nothing(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.fake("plugins.json", json.dumps(USER_KIT))
        self.markets(b)
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(), [])
        self.assertRegex(out, r"\[plugins\] ok: .*kit-code@agent-kit")

    def test_AC_4_2_project_scope_does_not_count(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.fake("plugins.json", json.dumps([dict(p, scope="project") for p in USER_KIT]))
        self.markets(b)
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(), ROOTS)

    def test_AC_4_3_a_known_public_marketplace_is_never_added_again(self):
        b = self.box()
        b.sign_in("alice@example.com")
        self.markets(b, "agent-kit", "hallmark")
        fake_tools.set_markets(b.home, dict(fake_tools.known(b.home), hallmark=fake_tools.directory("/elsewhere")))
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(), [ADD["addy-agent-skills"], ADD["design-plugins"]] + ROOTS)

    def test_step3_agent_kit_in_new_ai_setup_is_repointed_at_this_checkout(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.fake("plugins.json", json.dumps(USER_KIT))
        self.markets(b)
        old = os.path.join(b.home, "code", "new_ai_setup")
        fake_tools.set_markets(b.home, dict(fake_tools.known(b.home), **{"agent-kit": fake_tools.directory(old)}))
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(), [ADD["agent-kit"], KIT_UPDATE])
        self.assertIn("[plugins] run: claude plugin marketplace add " + ROOT, out)
        self.assertEqual(fake_tools.known(b.home)["agent-kit"], fake_tools.directory(ROOT))
        n = len(self.calls())
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(n), [], "converged")

    def test_step3_agent_kit_from_github_new_ai_setup_is_repointed(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.fake("plugins.json", json.dumps(USER_KIT))
        self.markets(b)
        fake_tools.set_markets(b.home, dict(fake_tools.known(b.home),
                                            **{"agent-kit": fake_tools.github("milosanokklis-debug/new_ai_setup")}))
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(), [ADD["agent-kit"], KIT_UPDATE])
        self.assertEqual(fake_tools.known(b.home)["agent-kit"], fake_tools.directory(ROOT))

    def test_step4_a_kit_plugin_behind_the_checkout_is_updated(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.fake("plugins.json", json.dumps([dict(p, version="0.20.1") if p["id"] == "kit-code@agent-kit" else p
                                           for p in USER_KIT]))
        self.markets(b)
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(), [["plugin", "update", "kit-code@agent-kit", "--scope", "user"]])
        self.assertIn("kit-code@agent-kit 0.20.1, this checkout has %s" % KIT_VERSION, out)
        n = len(self.calls())
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(n), [], "same version: no update")

    def test_AC_4_4_a_disabled_kit_plugin_is_enabled(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.fake("plugins.json", json.dumps([dict(p, enabled=p["id"] != "kit-core@agent-kit") for p in USER_KIT]))
        self.markets(b)
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(), [["plugin", "enable", "kit-core@agent-kit", "--scope", "user"]])

    def test_AC_4_3_marketplace_list_failure_adds_nothing(self):
        b = self.box()
        b.sign_in("alice@example.com")
        self.markets(b)
        b.fake("marketplace_list_fails", "1")
        p = b.run("--lane", "personal")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.changes(), [])
        self.assertFalse(os.path.exists(os.path.join(b.home, ".fake", "marketplace_repointed")))
        self.assertTrue([x for x in p.stdout.splitlines() if x.startswith("[plugins] next:")], p.stdout)

    def test_AC_4_1_a_missing_dependency_is_installed_by_name(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.fake("plugins.json", json.dumps([p for p in USER_KIT if p["id"] != "kit-core@agent-kit"]))
        self.markets(b)
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(), [install("kit-core@agent-kit")])
        n = len(self.calls())
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(n), [], "converged")

    def test_AC_4_6_dry_run_plans_and_second_run_changes_nothing(self):
        b = self.box()
        b.sign_in("alice@example.com")
        out = self.ok(b.run("--lane", "personal", "--dry-run"))
        for want in ("would run: claude plugin marketplace add addyosmani/agent-skills",
                     "would run: claude plugin marketplace add " + ROOT,
                     "would run: claude plugin marketplace add Nutlope/hallmark",
                     "would run: claude plugin marketplace add 0xdesign/design-plugin",
                     "would run: claude plugin install kit-code@agent-kit --scope user",
                     "would run: claude plugin install kit-design@agent-kit --scope user",
                     "would run: claude plugin install vercel-react-skills@agent-kit --scope user"):
            self.assertIn(want, out)
        self.assertEqual(self.changes(), [])
        self.ok(b.run("--lane", "personal"))
        n = len(self.calls())
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.changes(n), [])
        self.assertIn("[plugins] ok:", out)


if __name__ == "__main__":
    unittest.main()


class GuardTest(Case):
    """Step 6: after the plugins step nothing the hub uses points into the kit's former repo."""

    def old_kit(self, b):
        self.markets(b)
        old = os.path.join(b.home, "code", "new_ai_setup")
        fake_tools.set_markets(b.home, dict(fake_tools.known(b.home), **{"agent-kit": fake_tools.directory(old)}))
        b.fake("plugins.json", json.dumps(USER_KIT))
        return old

    def test_step6_guard_passes_after_the_repoint(self):
        b = self.box()
        b.sign_in("alice@example.com")
        self.old_kit(b)
        out = self.ok(b.run("--lane", "personal"))
        self.assertIn("[guard] ok:", out)

    def test_step6_repoint_failing_fails_setup_and_names_the_path(self):
        b = self.box()
        b.sign_in("alice@example.com")
        old = self.old_kit(b)
        b.fake("marketplace_add_fails", ROOT)
        p = b.run("--lane", "personal")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        guard = [x for x in p.stdout.splitlines() if x.startswith("[guard]")]
        self.assertTrue([x for x in guard if old in x and "known_marketplaces.json" in x], p.stdout)
        self.assertTrue([x for x in guard if old in x and "settings.json" in x], p.stdout)
        self.assertIn("guard", p.stdout.splitlines()[-1])

    def test_step6_dry_run_names_the_current_source_and_changes_nothing(self):
        b = self.box()
        b.sign_in("alice@example.com")
        old = self.old_kit(b)
        out = self.ok(b.run("--lane", "personal", "--dry-run"))
        self.assertIn("would run: claude plugin marketplace add " + ROOT, out)
        self.assertTrue([x for x in out.splitlines() if x.startswith("[guard]") and old in x], out)

    def test_step6_install_path_and_symlinks_into_the_old_repo_fail(self):
        b = self.box()
        b.sign_in("alice@example.com")
        self.markets(b)
        b.fake("plugins.json", json.dumps(USER_KIT))
        old = os.path.join(self.root, "new_ai_setup")
        os.makedirs(os.path.join(old, "skills", "x"))
        os.makedirs(os.path.join(b.home, ".claude", "skills"), exist_ok=True)
        os.symlink(os.path.join(old, "skills", "x"), os.path.join(b.home, ".claude", "skills", "x"))
        with open(os.path.join(b.home, ".claude", "plugins", "installed_plugins.json"), "w") as f:
            json.dump({"version": 2, "plugins": {
                "kit-code@agent-kit": [{"scope": "user", "installPath": os.path.join(old, "plugins", "kit-code")}],
                "kit-core@agent-kit": [{"scope": "project", "installPath": os.path.join(old, "plugins", "kit-core")}]}}, f)
        p = b.run("--lane", "personal")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        guard = "\n".join(x for x in p.stdout.splitlines() if x.startswith("[guard]"))
        self.assertIn(os.path.join(old, "plugins", "kit-code"), guard)
        self.assertNotIn(os.path.join(old, "plugins", "kit-core"), guard)  # project scope: not the hub's
        self.assertIn(os.path.join(b.home, ".claude", "skills", "x"), guard)

    def test_step6_dry_run_promises_the_repoint_only_for_the_agent_kit_source(self):
        b = self.box()
        b.sign_in("alice@example.com")
        old = self.old_kit(b)
        os.makedirs(os.path.join(old, "skills", "x"))
        os.makedirs(os.path.join(b.home, ".claude", "skills"), exist_ok=True)
        os.symlink(os.path.join(old, "skills", "x"), os.path.join(b.home, ".claude", "skills", "x"))
        out = self.ok(b.run("--lane", "personal", "--dry-run"))
        guard = [x for x in out.splitlines() if x.startswith("[guard]")]
        self.assertTrue([x for x in guard if "known_marketplaces.json" in x and "repoints agent-kit first" in x], out)
        self.assertTrue([x for x in guard if "symlink" in x and "repoints" not in x], out)

    def test_step6_another_marketplace_there_is_info_only(self):
        b = self.box()
        b.sign_in("alice@example.com")
        self.markets(b)
        b.fake("plugins.json", json.dumps(USER_KIT))
        old = os.path.join(b.home, "code", "new_ai_setup")  # in the home: a /tmp scratch source is pruned
        fake_tools.set_markets(b.home, dict(fake_tools.known(b.home), **{"agent-kit-ab": fake_tools.directory(old)}))
        out = self.ok(b.run("--lane", "personal"))
        self.assertIn("[guard] info: marketplace agent-kit-ab", out)
        self.assertIn("[guard] ok:", out)


class ToolsTest(Case):
    """Step 5: the kit's CLI tools (semgrep for the reviewer's MCP server, CodeGraph for code-graph) at their pins."""

    def uv_calls(self, n=0):
        return [c[2:] for c in self.calls()[n:] if c[0] == "uv"]

    def npm_calls(self, n=0):
        return [c[2:] for c in self.calls()[n:] if c[0] == "npm" and "codegraph" in c[-1]]

    def test_step5_missing_tools_are_installed_then_ok(self):
        b = self.box()
        b.sign_in("alice@example.com")
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.uv_calls(), [["tool", "install", "semgrep==1.183.0"]])
        self.assertEqual(self.npm_calls(), [self.npm_install(b)])
        self.assertIn("[tools] run: uv tool install semgrep==1.183.0", out)
        n = len(self.calls())
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual((self.uv_calls(n), self.npm_calls(n)), ([], []))
        self.assertIn("[tools] ok: semgrep 1.183.0", out)
        self.assertIn("[tools] ok: codegraph 1.6.7", out)

    def npm_install(self, b):
        return ["install", "--ignore-scripts", "--prefix", os.path.join(b.home, ".local", "share", "opsctl-codegraph"),
                "@colbymchenry/codegraph@1.6.7"]

    def test_step5_a_wrong_version_is_reinstalled(self):
        b = self.box()
        b.sign_in("alice@example.com")
        self.ok(b.run("--lane", "personal"))
        fake_tools.make_cli(b.bin, "semgrep", "1.0.0")
        real = os.path.join(b.home, ".local", "share", "opsctl-codegraph", "node_modules", ".bin")
        fake_tools.make_cli(real, "codegraph", "1.6.0")
        n = len(self.calls())
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.uv_calls(n), [["tool", "install", "semgrep==1.183.0"]])
        self.assertEqual(self.npm_calls(n), [self.npm_install(b)])

    def test_step5_the_users_own_codegraph_does_not_count_as_installed(self):
        b = self.box()
        b.sign_in("alice@example.com")
        own = os.path.join(b.home, ".local", "bin")
        os.makedirs(own)
        fake_tools.make_cli(own, "codegraph", "1.6.7")
        self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.npm_calls(), [self.npm_install(b)])

    def test_step5_codegraph_runs_without_the_callers_tokens_telemetry_or_downloads(self):
        b = self.box()
        b.sign_in("alice@example.com")
        self.ok(b.run("--lane", "personal"))
        real = os.path.join(b.home, ".local", "share", "opsctl-codegraph", "node_modules", ".bin", "codegraph")
        with open(real, "w") as f:
            f.write('#!/bin/sh\necho "args: $*"\nenv\n')
        p = subprocess.run([os.path.join(b.home, ".local", "bin", "codegraph"), "callers", "a b"], text=True, check=True,
                           env=dict(b.env, GH_TOKEN="ghp_x", ANTHROPIC_API_KEY="k"), capture_output=True)
        got = p.stdout.splitlines()
        self.assertEqual(got[0], "args: callers a b")
        for want in ("CODEGRAPH_TELEMETRY=0", "DO_NOT_TRACK=1", "CODEGRAPH_NO_DAEMON=1", "CODEGRAPH_NO_DOWNLOAD=1",
                     "HOME=" + b.home):
            self.assertIn(want, got)
        self.assertNotIn("GH_TOKEN", p.stdout)
        self.assertNotIn("ANTHROPIC", p.stdout)

    def test_step5_a_failed_codegraph_download_is_a_next_step_not_a_failed_setup(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.fake("npm_fails", "1")
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(len([x for x in out.splitlines() if x.startswith("[tools] next:") and "CodeGraph" in x]), 1, out)
        self.assertFalse(os.path.exists(os.path.join(b.home, ".local", "bin", "codegraph")))

    def test_step5_no_uv_is_an_owner_step(self):
        b = self.box()
        b.sign_in("alice@example.com")
        os.remove(os.path.join(b.bin, "uv"))
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.uv_calls(), [])
        line = [x for x in out.splitlines() if x.startswith("[tools] next:")]
        self.assertEqual(len(line), 1, out)
        self.assertIn("uv", line[0])

    def test_step5_dry_run_only_plans(self):
        b = self.box()
        b.sign_in("alice@example.com")
        out = self.ok(b.run("--lane", "personal", "--dry-run"))
        self.assertIn("[tools] would run: uv tool install semgrep==1.183.0", out)
        self.assertIn("[tools] would run: npm install --ignore-scripts", out)
        self.assertEqual((self.uv_calls(), self.npm_calls()), ([], []))


class WebToolsTest(Case):
    """agent-browser and Lightpanda for `opsctl web`, at their pins under the user's ~/.local; a failure only warns."""

    def bare(self):
        """A signed-in box without the two tools."""
        b = self.box()
        b.sign_in("alice@example.com")
        for t in ("agent-browser", "lightpanda"):
            os.remove(os.path.join(b.bin, t))
        return b

    def installs(self):
        return [c for c in self.calls() if c[0] == "npm" and "--global" in c or "lightpanda-io/browser" in c]

    def test_tools_at_their_pins_are_left_alone(self):
        b = self.box()
        b.sign_in("alice@example.com")
        out = self.ok(b.run("--lane", "personal"))
        self.assertIn("[web-tools] ok: agent-browser 0.45.1, lightpanda 1.0.11", out)
        self.assertEqual(self.installs(), [])

    def test_missing_tools_are_asked_for_at_their_pins_and_a_bad_download_only_warns(self):
        b = self.bare()
        out = self.ok(b.run("--lane", "personal"))
        npm, gh = self.installs()
        self.assertEqual(npm[2:], ["install", "--global", "--prefix", os.path.join(b.home, ".local"), "agent-browser@0.45.1"])
        self.assertEqual(gh[2:8], ["release", "download", "1.0.11", "-R", "lightpanda-io/browser", "-p"])
        self.assertIn("SHA-256", out)
        self.assertNotIn("failed:", out)
        self.assertEqual(os.listdir(os.path.join(b.home, ".local", "bin")), ["codegraph"])

    def test_a_failed_install_warns_and_setup_passes(self):
        b = self.bare()
        b.fake("lightpanda_release", "gone")
        out = self.ok(b.run("--lane", "personal"))
        self.assertIn("[web-tools] warn:", out)
        self.assertNotIn("; failed: ", out)

    def test_a_bin_folder_that_cannot_be_made_only_warns(self):
        b = self.bare()
        os.makedirs(os.path.join(b.home, ".local"))
        with open(os.path.join(b.home, ".local", "bin"), "w"):
            pass
        out = self.ok(b.run("--lane", "personal"))
        self.assertIn("[web-tools] warn:", out)
        self.assertIn("[device]", out)

    def test_a_download_with_the_recorded_sha_is_installed(self):
        from opsctl import setup, web
        b, out = self.bare(), io.StringIO()
        good = {platform.machine(): ("lightpanda-test", hashlib.sha256(fake_tools.LIGHTPANDA).hexdigest())}
        with mock.patch.object(web, "LIGHTPANDA_ASSETS", good):
            self.assertEqual(setup.main(["--lane", "personal"], env=dict(b.env), out=out), 0, out.getvalue())
        p = os.path.join(b.home, ".local", "bin", "lightpanda")
        self.assertTrue(os.access(p, os.X_OK))
        with open(p, "rb") as f:
            self.assertEqual(f.read(), fake_tools.LIGHTPANDA)

    def test_dry_run_only_plans(self):
        b = self.bare()
        out = self.ok(b.run("--lane", "personal", "--dry-run"))
        self.assertIn("[web-tools] would run: npm install --global", out)
        self.assertIn("[web-tools] would run: gh release download 1.0.11", out)
        self.assertEqual(self.installs(), [])
        self.assertFalse(os.path.exists(os.path.join(b.home, ".local", "bin")))


class ClaudeSettingsTest(Case):
    """The claude-settings step: advisor off and one auto-compact window, merged into ~/.claude/settings.json."""
    START = {"advisorModel": "fable", "permissions": {"allow": ["Bash(ls)"]}, "hooks": {"PreToolUse": []},
             "env": {"FOO": "1"}, "modelSettings": {"claude-opus-5-5": {"autoCompactWindow": 400000, "x": 1},
                                                     "claude-other": {"a": 1}}}

    def setup_box(self, text=None):
        b = self.box()
        b.sign_in("alice@example.com")
        self.path = os.path.join(b.home, ".claude", "settings.json")
        fake_tools.set_markets(b.home, fake_tools.ALL_SOURCES, settings=False)  # the plugins step adds nothing
        if text is not None:
            with open(self.path, "w") as f:
                f.write(text if isinstance(text, str) else json.dumps(text))
        return b

    def load(self):
        with open(self.path) as f:
            return json.load(f)

    def bytes(self):
        with open(self.path, "rb") as f:
            return f.read()

    def test_merges_keeps_other_keys_and_is_idempotent(self):
        b = self.setup_box(self.START)
        self.ok(b.run("--lane", "personal"))
        d = self.load()
        self.assertNotIn("advisorModel", d)
        self.assertEqual(d["env"], {"FOO": "1", "CLAUDE_CODE_DISABLE_ADVISOR_TOOL": "1"})
        self.assertEqual(AUTOCOMPACT_WINDOW, 250000)
        for m in AUTOCOMPACT_MODELS:
            self.assertEqual(d["modelSettings"][m]["autoCompactWindow"], AUTOCOMPACT_WINDOW)
        self.assertEqual(d["modelSettings"]["claude-opus-5-5"]["x"], 1)
        self.assertEqual(d["modelSettings"]["claude-other"], {"a": 1})
        self.assertEqual(d["permissions"], self.START["permissions"])
        self.assertEqual(d["hooks"], self.START["hooks"])
        before = self.bytes()
        out = self.ok(b.run("--lane", "personal"))
        self.assertIn("[claude-settings] ok:", out)
        self.assertEqual(self.bytes(), before)

    def test_no_file_is_created_0600(self):
        b = self.setup_box()
        self.ok(b.run("--lane", "personal"))
        d = self.load()
        self.assertEqual(sorted(d), ["env", "modelSettings"])
        for m in AUTOCOMPACT_MODELS:
            self.assertEqual(d["modelSettings"][m], {"autoCompactWindow": AUTOCOMPACT_WINDOW})
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_window_is_written_for_every_model_id(self):
        b = self.setup_box()
        self.ok(b.run("--lane", "personal"))
        models = self.load()["modelSettings"]
        for m in ("claude-opus-5-6", "claude-sonnet-5-6", "claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"):
            self.assertEqual(models.get(m), {"autoCompactWindow": 250000}, m)

    def test_invalid_json_is_left_alone(self):
        b = self.setup_box("{not json")
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.bytes(), b"{not json")
        self.assertIn("[claude-settings] next: fix", out)

    def test_non_object_model_entry_is_left_alone(self):
        text = '{"modelSettings":{"claude-sonnet-5-5":"bad"}}'
        b = self.setup_box(text)
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.bytes(), text.encode())
        self.assertIn("[claude-settings] next:", out)

    def test_dry_run_plans_the_write(self):
        b = self.setup_box(self.START)
        before = self.bytes()
        out = self.ok(b.run("--lane", "personal", "--dry-run"))
        self.assertIn("[claude-settings] would write: " + self.path, out)
        self.assertEqual(self.bytes(), before)


class ExploreTest(Case):
    """The roles' Explore subagent is installed from this repo's agents/."""

    def test_step1_setup_installs_explore_from_the_repo(self):
        from opsctl import agents
        b = self.box()
        b.sign_in("alice@example.com")
        self.ok(b.run("--lane", "personal"))
        text = b.read(".claude", "agents", "Explore.md")
        head = text.split("\n---\n", 1)[0]
        self.assertRegex(head, r"(?m)^name: Explore$")
        self.assertRegex(head, r"(?m)^model: haiku$")
        self.assertNotIn("agent-kit.sh", text)
        with open(os.path.join(ROOT, "agents", "Explore.md")) as f:
            self.assertEqual(text, f.read())
        self.assertNotIn("Explore", agents.EXTERNAL_AGENT_SERVERS)
        self.assertEqual(agents.mcp_servers("Explore"), set())


class PruneTest(Case):
    """Setup drops the plugin registry entries that point into /tmp scratch dirs, and only those."""

    def scratch_home(self, b):
        b.sign_in("alice@example.com")
        b.fake("plugins.json", json.dumps(USER_KIT))
        self.markets(b)
        fake_tools.set_markets(b.home, dict(fake_tools.known(b.home),
                                            **{"agent-kit-ab": fake_tools.directory("/tmp/claude-1002/x/kit-new"),
                                               "local-kit": fake_tools.directory("/opt/kits/local"),
                                               "dotdot-kit": fake_tools.directory("/tmp/../opt/kits/x")}))
        entry = {"scope": "project", "installPath": "/cache/kit-core/0.18.3", "version": "0.18.3"}
        keep = dict(entry, projectPath=os.path.join(b.home, "code", "proj"))
        srv = dict(entry, projectPath="/srv/tmp/proj")
        user = {"scope": "user", "installPath": "/cache/kit-core/0.21.0", "version": "0.21.0"}
        p = os.path.join(b.home, ".claude", "plugins", "installed_plugins.json")
        with open(p, "w") as f:
            json.dump({"version": 2, "plugins": {
                "kit-core@agent-kit": [dict(entry, projectPath="/tmp/kitwork.ab/t0"), keep, user,
                                       dict(entry, projectPath="/tmp/kit-smoke"), srv],
                "hallmark@hallmark": [dict(entry, projectPath="/tmp/kit-smoke")]}}, f, indent=2)
        os.chmod(p, 0o640)
        return p, [keep, user, srv]

    def removes(self, n=0):
        return [c[2:] for c in self.calls()[n:] if c[0] == "claude" and c[3:5] == ["marketplace", "remove"]]

    def test_step2_only_tmp_entries_are_dropped_and_a_rerun_changes_nothing(self):
        b = self.box()
        p, kept = self.scratch_home(b)
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.removes(), [["plugin", "marketplace", "remove", "agent-kit-ab"]])
        self.assertNotIn("agent-kit-ab", fake_tools.known(b.home))
        self.assertEqual(set(fake_tools.known(b.home)), set(fake_tools.ALL_SOURCES) | {"local-kit", "dotdot-kit"})
        with open(p) as f:
            self.assertEqual(json.load(f), {"version": 2, "plugins": {"kit-core@agent-kit": kept}})
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o640)
        self.assertIn("/tmp/kitwork.ab/t0", out)
        before, n = snapshot(b.home), len(self.calls())
        out = self.ok(b.run("--lane", "personal"))
        self.assertEqual(self.removes(n), [])
        self.assertEqual(fake_tools.changing(self.calls()[n:]), [])
        self.assertEqual(snapshot(b.home)[p], before[p])
        self.assertIn("[prune] ok:", out)

    def test_step2_dry_run_writes_nothing(self):
        b = self.box()
        p, _ = self.scratch_home(b)
        before = snapshot(b.home)
        out = self.ok(b.run("--lane", "personal", "--dry-run"))
        self.assertEqual(self.removes(), [])
        self.assertIn("would run: claude plugin marketplace remove agent-kit-ab", out)
        self.assertIn("would drop", out)
        self.assertEqual(snapshot(b.home)[p], before[p])
        self.assertIn("agent-kit-ab", fake_tools.known(b.home))

    def test_step2_an_oddly_shaped_file_is_left_for_the_owner(self):
        b = self.box()
        b.sign_in("alice@example.com")
        p = os.path.join(b.home, ".claude", "plugins", "installed_plugins.json")
        os.makedirs(os.path.dirname(p))
        with open(p, "w") as f:
            f.write('{"plugins": ["/tmp/kit-smoke"]}')
        out = self.ok(b.run("--lane", "personal"))
        with open(p) as f:
            self.assertEqual(f.read(), '{"plugins": ["/tmp/kit-smoke"]}')
        self.assertRegex(out, r"\[prune\] next: .*installed_plugins.json")


class FootprintTest(Case):
    """`opsctl status` lists what the hub uses from outside its repos, and the personal
    marketplaces apart."""

    def lines(self, b):
        from opsctl.setup import user_status
        out = user_status(b.env)
        return {k: v for k, _, v in (ln.partition(": ") for ln in out.splitlines())}

    def test_step3_outside_and_personal_lines(self):
        b = self.box()
        c = os.path.join(b.home, ".claude")
        os.makedirs(os.path.join(c, "agents"))
        for n in ("stray.md", "Explore.md", "ops-builder.md"):
            with open(os.path.join(c, "agents", n), "w") as f:
                f.write("---\nname: x\n---\n")
        for n in ("synced", "ui-stages"):
            os.makedirs(os.path.join(c, "skills", n))
        fake_tools.set_markets(b.home, {
            "old-kit": fake_tools.directory(os.path.join(b.home, "code", "new_ai_setup")),
            "agent-kit": fake_tools.directory(ROOT),
            "hallmark": fake_tools.github("Nutlope/hallmark"),
            "superpowers-marketplace": fake_tools.github("obra/superpowers-marketplace")})
        with open(os.path.join(c, "settings.json")) as f:
            s = json.load(f)
        s["enabledPlugins"] = {"hallmark@hallmark": True, "kit-code@agent-kit": True, "figma@synced": False,
                               "superpowers@superpowers-marketplace": True}
        s["hooks"] = {"SessionStart": [{"hooks": [{"type": "command", "command": "/opt/hooks/start.sh --x"},
                                                  {"type": "command", "command": ROOT + "/bin/opsctl hook"},
                                                  {"type": "command", "command": "true > /dev/null 2>&1"}]}]}
        with open(os.path.join(c, "settings.json"), "w") as f:
            json.dump(s, f)
        u = os.path.join(b.home, ".config", "systemd", "user")
        os.makedirs(u)
        for n, cmd in (("opsctl-listen.service", ROOT + "/bin/opsctl listen"), ("other.service", "/opt/other/run")):
            with open(os.path.join(u, n), "w") as f:
                f.write("[Service]\nExecStart=%s\n" % cmd)
        os.symlink(os.path.join(self.root, "gone.service"), os.path.join(u, "dangling.service"))
        got = self.lines(b)
        outside, personal = got["outside"], got["personal"]
        for want in ("stray.md", "synced", "old-kit", "new_ai_setup", "/opt/hooks/start.sh", "other.service",
                     "dangling.service"):
            self.assertIn(want, outside)
        for no in ("hallmark", "Explore", "ops-builder", "ui-stages", "agent-kit", "kit-code", "figma",
                   "opsctl-listen", "superpowers", "/dev/null"):
            self.assertNotIn(no, outside)
        self.assertIn("superpowers-marketplace", personal)

    def test_step3_a_clean_home_lists_nothing(self):
        b = self.box()
        got = self.lines(b)
        self.assertEqual((got["outside"], got["personal"]), ("none", "none"))
