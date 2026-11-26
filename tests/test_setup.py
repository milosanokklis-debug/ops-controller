"""user-setup step 2: `opsctl setup` / install.sh sets up one OS user (full or --user-only), idempotently, all under
that user's home except linger. Fake tools (tests/fake_tools.py) and temp HOMEs; nothing real is touched."""
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import tempfile
import unittest

from tests import fake_tools

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UNITS = ("opsctl-listen.service", "opsctl-watchdog.service", "opsctl-watchdog.timer", "opsctl-clean.service",
         "opsctl-clean.timer")
STEPS = ("[prereqs]", "[kit]", "[kit-setup]", "[client]", "[agents]", "[plugins]", "[claude]", "[claude-token]",
         "[github]", "[settings]", "[secrets]", "[units]", "[linger]", "[device]")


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

    def kit(self, b):
        return fake_tools.make_kit(os.path.join(self.root, "kit-" + b.user))

    def ok(self, p):
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout


class DryRunTest(Case):
    def test_AC_2_1_full_dry_run_is_a_per_user_plan(self):
        b = self.box(hub_on_path=False)
        out = self.ok(b.run("--lane", "personal", "--dry-run", script="install"))
        for step in STEPS:
            self.assertIn(step, out)
        self.assertIn("mode full", out)
        self.assertIn("lane personal", out)
        self.assertIn("client-v0.4.0", out)
        for want in ("/login", "claude setup-token", "gh auth login", "ops-hub keygen", "loginctl enable-linger alice"):
            self.assertIn(want, out)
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
        out = self.ok(b.run("--user-only", "--lane", "work", "--dry-run", "--kit", self.kit(b), script="install"))
        self.assertIn("mode user-only", out)
        self.assertIn("lane work", out)
        self.assertRegex(out, r"\[prereqs\] check: docker cloudflared not found")
        prereqs = [line for line in out.splitlines() if line.startswith("[prereqs]")]
        for line in prereqs:
            self.assertNotRegex(line, r"\bsudo\b|apt|install ")
        for step in ("[claude]", "[github]", "[settings]", "[units]", "[device]"):
            self.assertIn(step, out)
        self.assertIn("ops-hub keygen", out)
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
        self.assertTrue(os.path.isdir(os.path.join(b.home, "code", "new_ai_setup")), "kit cloned under home")
        for want in ("/login", "claude setup-token", "secret-tool store --label=claude service claude-code account "
                     "oauth-token", "gh auth login", "ops-hub set-device", dev["public_key"], "alice@" + host()):
            self.assertIn(want, out)
        cs = self.calls()
        self.assertIn(["setup.sh", "alice"], cs)
        self.assertTrue(any(c[0] == "systemctl" and "enable" in c for c in cs))
        self.assertTrue(any(c[0] == "loginctl" and "enable-linger" in c for c in cs))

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
        kit = self.kit(b)
        self.ok(b.run("--lane", "personal", "--kit", kit))
        b.register("dev-alice")
        before = snapshot(b.home)
        n = len(self.calls())
        out = self.ok(b.run("--lane", "personal", "--kit", kit))
        self.assertEqual(fake_tools.changing(self.calls()[n:]), [])
        self.assertEqual(snapshot(b.home), before)
        for step in STEPS:
            lines = [line for line in out.splitlines() if line.startswith(step + " ")]
            self.assertTrue(any(" ok: " in line for line in lines), step)
            for line in lines:
                self.assertNotRegex(line, r"\b(run|wrote|next):", line)
        self.assertNotIn("next:", out)

    def test_AC_2_5_two_users_on_one_host_are_two_devices(self):
        a, b = self.box("alice"), self.box("bob")
        a.sign_in("alice@example.com")
        b.sign_in("bob@example.com")
        self.ok(a.run("--lane", "personal", "--kit", self.kit(a)))
        out = self.ok(b.run("--user-only", "--lane", "work", "--kit", self.kit(b)))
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
        kit = self.kit(b)
        self.ok(b.run("--lane", "personal", "--kit", kit))
        b.register("dev-alice")
        before = b.read(".config", "opsctl", "settings.json")
        p = b.run("--lane", "work", "--kit", kit)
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
        kit = self.kit(b)
        for bad in ("me/*=not a login!", "no-slash=alice", "me/*="):
            p = b.run("--lane", "personal", "--kit", kit, "--github", bad)
            self.assertEqual(p.returncode, 2, bad + p.stdout + p.stderr)
            self.assertNotIn("Traceback", p.stderr)
            self.assertEqual(fake_tools.changing(self.calls()), [], bad)
            self.assertEqual(os.listdir(b.home), [], bad)

    def test_AC_4_1_documented_layout_kit_cloned_first(self):
        """owner-steps.md: clone the kit, then ops-controller into its projects/, then install (no --kit)."""
        b = self.box()
        kit = fake_tools.make_kit(os.path.join(b.home, "code", "new_ai_setup"))
        os.makedirs(os.path.join(kit, "projects", "ops-controller"))
        out = self.ok(b.run("--user-only", "--lane", "work", "--dry-run", script="install"))
        self.assertIn("[kit] ok: %s" % kit, out)
        with open(os.path.join(ROOT, "docs", "owner-steps.md")) as f:
            doc = f.read()
        for want in ("gh repo clone milosanokklis-debug/new_ai_setup ~/code/new_ai_setup",
                     "gh repo clone milosanokklis-debug/ops-controller ~/code/new_ai_setup/projects/ops-controller",
                     "./install.sh --lane work", "./install.sh --user-only --lane work", "concierge", "8788"):
            self.assertIn(want, doc)

    def test_AC_4_1_kit_dir_without_a_kit_says_how_to_clone(self):
        """Only projects/ in ~/code/new_ai_setup (ops-controller cloned before the kit): stop with the exact fix."""
        b = self.box()
        os.makedirs(os.path.join(b.home, "code", "new_ai_setup", "projects", "ops-controller"))
        p = b.run("--lane", "work", "--dry-run", script="install")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn("gh repo clone milosanokklis-debug/new_ai_setup", p.stdout)
        self.assertNotIn("Traceback", p.stderr)

    def test_AC_2_8_existing_secrets_file_is_left_alone(self):
        b = self.box()
        d = os.path.join(b.home, ".config", "ops")
        os.makedirs(d, mode=0o700)
        p = os.path.join(d, "secrets.env")
        with open(p, "w") as f:
            f.write("X=1\n")
        os.chmod(p, 0o640)
        st = os.stat(p)
        self.ok(b.run("--lane", "personal", "--kit", self.kit(b)))
        with open(p) as f:
            self.assertEqual(f.read(), "X=1\n")
        self.assertEqual(os.stat(p).st_mtime_ns, st.st_mtime_ns)
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o640)


if __name__ == "__main__":
    unittest.main()
