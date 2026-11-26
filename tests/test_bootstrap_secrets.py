"""bootstrap.sh sign-ins and secrets: each tool's own flow, no value echoed, logged or stored (run file step 3)."""
import json
import os
import stat
import tempfile
import unittest

from tests import fake_boot

HUB_VALUES = {"LINK_SECRET": "SENTINEL_LINK_VALUE_1", "REPLAN_SECRET": "SENTINEL_REPLAN_VALUE_2",
              "MCP_TOKEN_PERSONAL": "SENTINEL_MCP_VALUE_3"}  # GITHUB_WEBHOOK_SECRET, MCP_TOKEN_WORK left empty
GOOGLE_SECRET = "SENTINEL_GOOGLE_CLIENT_VALUE"
ACCESS_SECRET = "SENTINEL_ACCESS_CLIENT_VALUE"
WEB = {"APP_URL": "https://golem.milovonklis.cc", "ACCESS_TEAM_DOMAIN": "little-heart-1c6e.cloudflareaccess.com",
       "ACCESS_AUD": "SENTINEL_WEB_AUD", "CONCIERGE_URL": "https://concierge.milovonklis.cc",
       "CONCIERGE_ACCESS_CLIENT_ID": "SENTINEL_WEB_CID", "CONCIERGE_ACCESS_CLIENT_SECRET": "SENTINEL_WEB_CSECRET"}
SENTINELS = list(HUB_VALUES.values()) + [GOOGLE_SECRET, ACCESS_SECRET, "SENTINEL_WEB_AUD", "SENTINEL_WEB_CID",
                                         "SENTINEL_WEB_CSECRET"]
# What the user types, in the order the full personal run asks for it.
TYPED = "\n".join([
    "Tester", "tester@example.com",           # github: git name and email
    fake_boot.TOKEN_TEXT,                     # claude: pasted at secret-tool's prompt
    "pc-dev-1",                               # pc-agents: the device id the website gave ops-pc-agents
    "google-client-id", GOOGLE_SECRET,        # pc-agents: email setup-client
    "school", "",                             # pc-agents: one mailbox, then done
    "access-client-id", ACCESS_SECRET,        # pc-agents: concierge setup-token
    "y",                                      # hub: this user owns it
    "dev-1",                                  # device: the id the website shows
]) + "\n"
MARK = "# >>> ops bootstrap: Claude Code token from the keychain >>>"


class SecretsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = fake_boot.make(self.tmp.name)
        self.home = self.env["HOME"]
        self.planner = os.path.join(self.home, "code", "new_ai_setup", "projects", "personal-planner")
        fake_boot.set_knob(self.env, "editor.json", HUB_VALUES)

    def tearDown(self):
        self.tmp.cleanup()

    def write_web_env(self, names):
        os.makedirs(self.planner, exist_ok=True)
        with open(os.path.join(self.planner, ".env"), "w") as f:
            f.write("".join("%s=%s\n" % (n, WEB[n]) for n in names))

    def full_run(self):
        self.write_web_env(WEB)
        p = fake_boot.run(self.env, "--lane", "personal", stdin=TYPED)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p

    def path(self, *p):
        return os.path.join(self.home, *p)

    def read(self, *p):
        with open(self.path(*p)) as f:
            return f.read()

    def test_AC_3_1_no_value_leaks(self):
        p = self.full_run()
        out = p.stdout + p.stderr
        self.assertEqual(out.count(fake_boot.TOKEN_TEXT), 1, "only claude setup-token's own print shows the token")
        for s in SENTINELS:
            self.assertNotIn(s, out, s)
        log = [json.dumps(fake_boot.argv(c)) for c in fake_boot.calls(self.env)]
        for s in SENTINELS + [fake_boot.TOKEN_TEXT]:
            self.assertFalse(any(s in c for c in log), s)
        allowed = {os.path.join(".config", "ops", "secrets.env"),
                   os.path.relpath(os.path.join(self.planner, ".env"), self.home)}
        for rel in fake_boot.tree(self.home):
            full = self.path(rel)
            if rel in allowed or not os.path.isfile(full) or os.path.islink(full):
                continue
            with open(full, "rb") as f:
                data = f.read()
            for s in SENTINELS + [fake_boot.TOKEN_TEXT]:
                self.assertNotIn(s.encode(), data, "%s in %s" % (s, rel))
        st = self.read(".config", "ops", "bootstrap.state")
        self.assertNotIn("SENTINEL", st)
        kc = fake_boot.keychain(self.env)
        self.assertEqual(kc["service/ops-pc-agents/account/access-client-secret"], ACCESS_SECRET)
        self.assertIn(GOOGLE_SECRET, kc["service/ops-pc-agents/account/google-client"])

    def test_AC_3_2_token_goes_to_keychain_and_profile_reads_it(self):
        self.full_run()
        self.assertEqual(fake_boot.keychain(self.env)["service/claude-code/account/oauth-token"], fake_boot.TOKEN_TEXT)
        cs = [fake_boot.argv(c) for c in fake_boot.calls(self.env)]
        self.assertIn(["secret-tool", "store", "--label=claude", "service", "claude-code", "account", "oauth-token"], cs)
        self.assertIn(["claude", "auth", "login"], cs)
        self.assertIn(["claude", "setup-token"], cs)
        fake_boot.run(self.env, "--lane", "personal", "--only", "claude")
        prof = self.read(".profile")
        self.assertEqual(prof.count(MARK), 1)
        self.assertIn("CLAUDE_CODE_OAUTH_TOKEN", prof)
        self.assertIn("secret-tool lookup service claude-code account oauth-token", prof)
        self.assertIn("timeout", prof)
        self.assertNotIn(fake_boot.TOKEN_TEXT, prof)

    def test_AC_3_3_secrets_template_is_names_only_and_0600(self):
        fake_boot.set_knob(self.env, "editor.json", {})
        p = fake_boot.run(self.env, "--lane", "personal", "--only", "secrets")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        f = self.path(".config", "ops", "secrets.env")
        self.assertEqual(stat.S_IMODE(os.stat(f).st_mode), 0o600)
        body = self.read(".config", "ops", "secrets.env")
        for n in ("LINK_SECRET", "REPLAN_SECRET", "GITHUB_WEBHOOK_SECRET", "MCP_TOKEN_PERSONAL", "MCP_TOKEN_WORK"):
            self.assertRegex(body, r"(?m)^%s=$" % n)
        for ln in body.splitlines():
            self.assertTrue(ln.startswith("#") or ln.endswith("=") or not ln.strip(), ln)
        self.assertTrue(any(fake_boot.argv(c)[0] == "fake-editor" for c in fake_boot.calls(self.env)))

    def test_AC_3_3_existing_secrets_file_is_left_alone(self):
        os.makedirs(self.path(".config", "ops"))
        f = self.path(".config", "ops", "secrets.env")
        with open(f, "w") as g:
            g.write("LINK_SECRET=SENTINEL_LINK_VALUE_1\n")
        os.chmod(f, 0o600)
        st = os.stat(f)
        p = fake_boot.run(self.env, "--lane", "personal", "--only", "secrets")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("secrets: done", p.stdout)
        after = os.stat(f)  # the file itself is untouched (the state file next to it may record "done")
        self.assertEqual((after.st_size, after.st_mtime_ns, after.st_mode), (st.st_size, st.st_mtime_ns, st.st_mode))
        self.assertEqual(self.read(".config", "ops", "secrets.env"), "LINK_SECRET=SENTINEL_LINK_VALUE_1\n")
        self.assertNotIn("SENTINEL", self.read(".config", "ops", "bootstrap.state"))
        self.assertFalse(any(fake_boot.argv(c)[0] == "fake-editor" for c in fake_boot.calls(self.env)))

    def test_AC_3_4_hub_secrets_on_stdin_then_migrate_deploy_health(self):
        self.full_run()
        self.assertEqual(fake_boot.wrangler_secrets(self.env), HUB_VALUES)
        cs = [fake_boot.argv(c) for c in fake_boot.calls(self.env)]
        puts = [c for c in cs if c[:4] == ["npx", "wrangler", "secret", "put"]]
        self.assertEqual(sorted(c[4] for c in puts), sorted(HUB_VALUES))
        self.assertTrue(all(len(c) == 5 for c in puts), puts)
        def at(pred):
            return next(i for i, c in enumerate(cs) if pred(c))
        login = at(lambda c: c[:3] == ["npx", "wrangler", "login"])
        put = at(lambda c: c[:4] == ["npx", "wrangler", "secret", "put"])
        export = at(lambda c: c[:4] == ["npx", "wrangler", "d1", "export"])
        migrate = at(lambda c: c[:6] == ["npx", "wrangler", "d1", "migrations", "apply", "ops-hub"] and "--remote" in c)
        deploy = at(lambda c: c[:3] == ["npx", "wrangler", "deploy"])
        health = at(lambda c: c[0] == "curl" and any(x.endswith("/health") for x in c))
        self.assertTrue(login < put < export < migrate < deploy < health, (login, put, export, migrate, deploy, health))
        export_call = cs[export]
        self.assertFalse(any(x.startswith(os.path.join(self.home, "code")) for x in export_call), export_call)

    def test_AC_3_5_website_missing_names_stops_before_rebuild(self):
        os.makedirs(os.path.join(self.planner, ".git"))
        self.write_web_env([n for n in WEB if n != "CONCIERGE_URL"])
        p = fake_boot.run(self.env, "--lane", "personal", "--only", "website")
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        out = p.stdout + p.stderr
        self.assertRegex(out, r"(?m)^fix: .*CONCIERGE_URL")
        for s in SENTINELS:
            self.assertNotIn(s, out)
        self.assertFalse(any(fake_boot.argv(c)[:2] == ["docker", "compose"] for c in fake_boot.calls(self.env)))
        self.write_web_env(WEB)
        q = fake_boot.run(self.env, "--lane", "personal", "--only", "website")
        self.assertEqual(q.returncode, 0, q.stdout + q.stderr)
        self.assertTrue(any(fake_boot.argv(c)[:2] == ["docker", "compose"] and "--build" in c
                            for c in fake_boot.calls(self.env)))

    def test_AC_3_6_device_shows_id_lane_key_and_links_it(self):
        p = self.full_run()
        self.assertIn("tester@%s" % fake_boot.host(), p.stdout)
        self.assertIn(fake_boot.PUBKEY, p.stdout)
        self.assertRegex(p.stdout, r"lane:? personal")
        cs = [fake_boot.argv(c) for c in fake_boot.calls(self.env)]
        self.assertIn(["xdg-open", "https://golem.milovonklis.cc/ops"], cs)
        i = cs.index(["ops-hub", "set-device", "dev-1", "--url", "https://hub.milovonklis.cc"])
        self.assertIn(["opsctl", "status"], cs[i + 1:])
        self.assertIn("device: done", p.stdout)

    def test_AC_3_7_full_rerun_is_all_done_and_changes_nothing(self):
        self.full_run()
        before, n = fake_boot.tree(self.home), len(fake_boot.calls(self.env))
        p = fake_boot.run(self.env, "--lane", "personal")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        for step in ("tools", "github", "repos", "kit", "claude", "secrets", "coding", "pc-agents", "hub",
                     "website", "device"):
            self.assertIn("%s: done" % step, p.stdout)
        self.assertNotIn("needs you", p.stdout.split("finish")[1].replace("needs you: GITHUB_WEBHOOK_SECRET", ""
                                                                         ).replace(" MCP_TOKEN_WORK", ""))
        self.assertEqual(fake_boot.changing(fake_boot.calls(self.env)[n:]), [])
        self.assertEqual(fake_boot.tree(self.home), before)

    def test_AC_3_7_pc_agents_uses_its_install_when_present(self):
        fake_boot.set_knob(self.env, "pc_install", "")
        typed = TYPED.replace("pc-dev-1\n", "")
        self.write_web_env(WEB)
        p = fake_boot.run(self.env, "--lane", "personal", stdin=typed)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        cs = [fake_boot.argv(c) for c in fake_boot.calls(self.env)]
        self.assertIn(["ops-pc-agents-install", "--lane", "personal"], cs)
        self.assertFalse(any(c[:3] == ["ops-pc", "device", "init"] for c in cs))


if __name__ == "__main__":
    unittest.main()
