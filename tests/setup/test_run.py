"""setup.sh personal lane against stubs: secrets, Cloudflare, the services, a full run (run file step 2)."""
import json
import os
import re
import tempfile
import time
import unittest

from tests.setup import cfstub, fakes

NAME_EMAIL = "Tester\ntester@example.com\n"
CLAUDE_KEY = "service/claude-code/account/oauth-token"
APPS = ("golem", "ops-hub", "ops-pc concierge", "ops-pc tts")
GEN = ("LINK_SECRET", "GITHUB_WEBHOOK_SECRET", "MCP_TOKEN_PERSONAL", "MCP_TOKEN_WORK", "REPLAN_SECRET")
WEB_STDIN = "gsecret-SENTINEL\n\nme@example.com\n\n"   # GOOGLE_CLIENT_SECRET, picker (optional), ALLOWED_EMAILS, anthropic
PC_STDIN = "cid-1\ncsecret-SENTINEL\nschool\n\n"         # Google client id + secret, one mailbox, then done


def read_env(path):
    out = {}
    with open(path) as f:
        for ln in f.read().splitlines():
            if "=" in ln and not ln.lstrip().startswith("#"):
                k, v = ln.split("=", 1)
                out[k.strip()] = v
    return out


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = fakes.make(self.tmp.name)
        self.stub = cfstub.CFStub().start()
        self.env["OPS_SETUP_CF_API"] = self.stub.base
        self.outs = []

    def tearDown(self):
        self.stub.stop()
        self.tmp.cleanup()

    def run_setup(self, *args, stdin="", rc=0):
        if "--lane" not in args:
            args = ("--lane", "personal") + args
        p = fakes.run(self.env, *args, stdin=stdin)
        self.outs += [p.stdout, p.stderr]
        if rc is not None:
            self.assertEqual(p.returncode, rc, p.stdout + p.stderr)
        return p

    def only(self, step, stdin="", rc=0):
        return self.run_setup("--only", step, stdin=stdin, rc=rc)

    def prep(self, *steps):
        feeds = {"github": NAME_EMAIL, "claude": fakes.TOKEN_TEXT + "\n", "cloudflare": cfstub.TOKEN + "\n",
                 "qol-agents": PC_STDIN}
        for s in ("github", "repos") + steps:
            self.only(s, feeds.get(s, ""))

    def assert_rerun_changes_nothing(self, *args, stdin=""):
        before, n, w = fakes.tree(self.env["HOME"]), len(fakes.calls(self.env)), len(self.stub.writes())
        p = self.run_setup(*args, stdin=stdin)
        self.assertEqual(fakes.changing(fakes.calls(self.env)[n:]), [])
        self.assertEqual(fakes.tree(self.env["HOME"]), before)
        self.assertEqual(self.stub.writes()[w:], [])
        return p

    def secrets_env(self):
        return read_env(os.path.join(self.env["HOME"], ".config", "ops", "secrets.env"))

    def cache(self):
        with open(os.path.join(self.env["HOME"], ".config", "ops", "cloudflare.json")) as f:
            return json.load(f)

    def planner_env(self):
        return read_env(fakes.code(self.env, "personal-planner", ".env"))

    def argvs(self):
        return [fakes.argv(c) for c in fakes.calls(self.env)]

    # ---- AC-2.1 ----
    def test_AC_2_1_no_keyring_falls_back_to_files_in_time(self):
        for knob in ("hang", "fail"):
            with self.subTest(knob=knob):
                env = fakes.make(os.path.join(self.tmp.name, knob))
                fakes.set_knob(env, "keyring", knob)
                t = time.time()
                p = fakes.run(env, "--lane", "personal", "--only", "store", stdin="f\n")
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertLess(time.time() - t, 20)
                self.assertEqual(fakes.state(env).get("secret_store"), "file")
                self.assertIn("sudo apt install gnome-keyring libsecret-tools", p.stdout)

    def test_AC_2_1_working_keyring_is_used_without_a_prompt(self):
        p = self.only("store")
        self.assertEqual(fakes.state(self.env).get("secret_store"), "keyring")
        self.assertNotIn("gnome-keyring", p.stdout)

    # ---- AC-2.2 ----
    def test_AC_2_2_claude_token_checked_and_stored_in_keyring(self):
        self.prep("store")
        self.only("claude", "not-a-token\n", rc=1)
        self.assertNotIn(CLAUDE_KEY, fakes.keychain(self.env))
        self.only("claude", fakes.TOKEN_TEXT + "\n")
        self.assertEqual(fakes.keychain(self.env)[CLAUDE_KEY], fakes.TOKEN_TEXT)
        self.only("claude")
        with open(os.path.join(self.env["HOME"], ".profile")) as f:
            self.assertEqual(f.read().count(">>> ops setup: Claude Code token"), 1)
        for t in fakes.leak_texts(self.env, self.outs):
            self.assertNotIn(fakes.TOKEN_TEXT, t)

    def test_AC_2_2_claude_token_goes_to_a_0600_file_without_keyring(self):
        fakes.set_knob(self.env, "keyring", "fail")
        self.prep()
        self.only("store", "f\n")
        self.only("claude", "sk-ant-oat01-short\n", rc=1)
        p = os.path.join(self.env["HOME"], ".config", "ops", "claude-token")
        self.assertFalse(os.path.exists(p))
        self.only("claude", fakes.TOKEN_TEXT + "\n")
        self.assertEqual(fakes.mode(p), 0o600)
        with open(p) as f:
            self.assertEqual(f.read().strip(), fakes.TOKEN_TEXT)
        with open(os.path.join(self.env["HOME"], ".profile")) as f:
            self.assertIn("ops/claude-token", f.read())

    def test_AC_2_1_xdg_config_home_is_respected(self):
        xdg = os.path.join(self.tmp.name, "xdgconf")
        self.env["XDG_CONFIG_HOME"] = xdg
        fakes.set_knob(self.env, "keyring", "fail")
        self.prep()
        self.only("store", "f\n")
        self.only("claude", fakes.TOKEN_TEXT + "\n")
        p = os.path.join(xdg, "ops", "claude-token")
        self.assertEqual(fakes.mode(p), 0o600)
        self.assertFalse(os.path.exists(os.path.join(self.env["HOME"], ".config", "ops")))
        with open(os.path.join(self.env["HOME"], ".profile")) as f:
            self.assertIn(p, f.read())   # the resolved path, not an unexported variable

    # ---- AC-2.3 ----
    def test_AC_2_3_generated_secrets_keep_existing_values(self):
        d = os.path.join(self.env["HOME"], ".config", "ops")
        os.makedirs(d)
        with open(os.path.join(d, "secrets.env"), "w") as f:
            f.write("# mine\nLINK_SECRET=keepme\nOTHER=x\n")
        self.only("secrets")
        s = self.secrets_env()
        self.assertEqual(s["LINK_SECRET"], "keepme")
        self.assertEqual(s["OTHER"], "x")
        for n in GEN[1:]:
            self.assertRegex(s[n], r"^[0-9a-f]{64}$", n)
        self.assertEqual(fakes.mode(os.path.join(d, "secrets.env")), 0o600)
        self.assert_rerun_changes_nothing("--only", "secrets")

    # ---- AC-2.4 ----
    def test_AC_2_4_cloudflare_reads_creates_once_and_keeps_policies(self):
        self.prep("store")
        self.only("cloudflare", cfstub.TOKEN + "\n")
        c = self.cache()
        self.assertEqual(c["account_id"], cfstub.ACCOUNT)
        self.assertEqual(c["zone_id"], cfstub.ZONE)
        self.assertEqual(c["team_domain"], cfstub.TEAM)
        for a in APPS:
            self.assertEqual(c["auds"][a], cfstub.aud(a), a)
        for name in ("planner-concierge", "ops-pc-concierge", "planner-hub"):
            self.assertIsNotNone(self.stub.token_by_name(name), name)
            pol = self.stub.policy_by_name(name)
            self.assertEqual(pol["decision"], "non_identity")
            self.assertEqual(pol["include"], [{"service_token": {"token_id": self.stub.token_by_name(name)["id"]}}])
        attached = {a: [p["name"] for p in self.stub.app_by_name(a)["policies"]] for a in APPS}
        self.assertEqual(attached["ops-pc concierge"], ["ops-hub owner", "planner-concierge"])
        self.assertEqual(attached["ops-pc tts"], ["ops-hub owner", "planner-concierge"])
        self.assertEqual(attached["ops-hub"], ["ops-hub owner", "ops-pc-concierge", "planner-hub"])
        self.assertEqual(attached["golem"], ["ops-hub owner", "opsctl-planner"])
        for a in ("ops-pc concierge", "ops-pc tts", "ops-hub"):
            app = self.stub.app_by_name(a)
            self.assertEqual(app["session_duration"], "24h", a)
            self.assertEqual(app["domain"], a.replace(" ", "-") + ".example.com", a)
        tok = self.stub.token_by_name("planner-concierge")
        self.assertEqual(self.planner_env()["CONCIERGE_ACCESS_CLIENT_ID"], tok["client_id"])
        self.assertEqual(self.planner_env()["CONCIERGE_ACCESS_CLIENT_SECRET"], tok["secret"])
        pc = fakes.keychain(self.env)
        self.assertEqual(pc["service/ops-qol-agents/account/access-client-secret"],
                         self.stub.token_by_name("ops-pc-concierge")["secret"])
        hub = self.stub.token_by_name("planner-hub")
        self.assertEqual(self.planner_env()["OPS_HUB_ACCESS_CLIENT_ID"], hub["client_id"])   # AC-2.1
        self.assertEqual(self.planner_env()["OPS_HUB_ACCESS_CLIENT_SECRET"], hub["secret"])
        self.assertEqual(len([p for p in self.stub.policies.values() if p["name"] == "planner-hub"]), 1)
        self.assertEqual(len(self.stub.tokens), 4)
        self.assertEqual(self.planner_env()["ACCESS_SERVICE_CLIENT_IDS"],
                         self.stub.token_by_name("opsctl-planner")["client_id"])
        self.assert_rerun_changes_nothing("--only", "cloudflare")
        self.assertEqual(len(self.stub.tokens), 4)
        for t in fakes.leak_texts(self.env, self.outs):
            for s in [cfstub.TOKEN] + self.stub.issued:
                self.assertNotIn(s, t)

    def test_opsctl_planner_id_is_appended_and_its_secret_never_printed(self):
        self.prep("store")
        os.makedirs(os.path.dirname(fakes.code(self.env, "personal-planner", ".env")), exist_ok=True)
        with open(fakes.code(self.env, "personal-planner", ".env"), "w") as f:
            f.write("ACCESS_SERVICE_CLIENT_IDS=other.access\n")
        p = self.only("cloudflare", cfstub.TOKEN + "\n")
        tok = self.stub.token_by_name("opsctl-planner")
        self.assertEqual(self.planner_env()["ACCESS_SERVICE_CLIENT_IDS"], "other.access,%s" % tok["client_id"])
        self.assertNotIn(tok["secret"], p.stdout + p.stderr)
        self.assertEqual(self.stub.app_by_name("golem")["policies"][-1]["name"], "opsctl-planner")

    def test_AC_2_4_app_with_a_legacy_policy_is_not_rewritten(self):
        app = self.stub.app_by_name("ops-pc tts")
        app["policies"].append({"id": "pol-legacy", "name": "old app policy", "decision": "allow", "precedence": 2,
                                "reusable": False})
        self.prep("store")
        p = self.only("cloudflare", cfstub.TOKEN + "\n", rc=1)
        self.assertIn("ops-pc tts", p.stdout)
        self.assertFalse([r for r in self.stub.requests if r[0] == "PUT" and r[1].endswith("/" + app["id"])])
        self.assertEqual([x["name"] for x in app["policies"]], ["ops-hub owner", "old app policy"])

    def test_AC_2_4_tunnel_mismatch_is_reported_not_changed(self):
        self.stub.dns["tts.example.com"] = "17056587-0000-4000-8000-000000000002.cfargotunnel.com"
        self.stub.ingress[cfstub.TUNNEL][0]["service"] = "http://localhost:3999"
        self.prep("store")
        p = self.only("cloudflare", cfstub.TOKEN + "\n")
        self.assertRegex(p.stdout, r"(?m)mismatch.*tts")
        self.assertRegex(p.stdout, r"(?m)mismatch.*golem")
        for m, path, _ in self.stub.requests:
            self.assertNotEqual(m, "DELETE")
            if m != "GET":
                self.assertNotRegex(path, r"cfd_tunnel|dns_records")

    # ---- AC-2.5 ----
    def test_AC_2_5_existing_token_without_local_secret_rotates_only_on_yes(self):
        for n in ("planner-concierge", "ops-pc-concierge", "planner-hub"):
            self.stub.add_token(n)
        self.prep("store")
        self.only("cloudflare", cfstub.TOKEN + "\nn\nn\nn\n", rc=1)
        self.assertFalse([r for r in self.stub.requests if r[1].endswith("/rotate")])
        self.only("cloudflare", "y\ny\ny\n")   # the API token is stored now: only the three rotate answers
        self.assertEqual(len([r for r in self.stub.requests if r[1].endswith("/rotate")]), 3)
        self.assertEqual(len(self.stub.tokens), 4)
        self.assertEqual(self.planner_env()["OPS_HUB_ACCESS_CLIENT_SECRET"],
                         self.stub.token_by_name("planner-hub")["secret"])
        self.assertEqual(self.planner_env()["CONCIERGE_ACCESS_CLIENT_SECRET"],
                         self.stub.token_by_name("planner-concierge")["secret"])

    def test_AC_2_2_planner_hub_token_already_in_env_is_kept_without_a_prompt(self):
        tok = self.stub.add_token("planner-hub")
        self.prep("store")
        envp = fakes.code(self.env, "personal-planner", ".env")
        with open(envp, "w") as f:
            f.write("OPS_HUB_ACCESS_CLIENT_ID=%s\nOPS_HUB_ACCESS_CLIENT_SECRET=%s\n" % (tok["client_id"], tok["secret"]))
        with open(envp) as f:
            before = f.read()
        self.only("cloudflare", cfstub.TOKEN + "\n")   # no rotate answers on stdin: a prompt would fail the run
        self.assertEqual(self.planner_env()["OPS_HUB_ACCESS_CLIENT_SECRET"], tok["secret"])
        self.assertEqual(self.planner_env()["OPS_HUB_ACCESS_CLIENT_ID"], tok["client_id"])
        self.assertTrue(before.startswith("OPS_HUB_ACCESS_CLIENT_ID=%s\nOPS_HUB_ACCESS_CLIENT_SECRET=%s\n" % (tok["client_id"], tok["secret"])))
        self.assertEqual(len([t for t in self.stub.tokens.values() if t["name"] == "planner-hub"]), 1)
        self.assertFalse([r for r in self.stub.requests if r[1].endswith("/rotate")])
        pol = self.stub.policy_by_name("planner-hub")
        self.assertIsNotNone(pol)
        self.assertIn(pol["id"], [p["id"] for p in self.stub.app_by_name("ops-hub")["policies"]])
        self.assert_rerun_changes_nothing("--only", "cloudflare")

    def test_AC_2_3_website_fills_site_names_even_when_the_example_lacks_them(self):
        fakes.set_knob(self.env, "env_example", "# only this one\nGOOGLE_CLIENT_ID=\n")
        self.prep("store")
        envp = fakes.code(self.env, "personal-planner", ".env")
        with open(envp, "w") as f:
            f.write("GOOGLE_CLIENT_ID=keepid\n")
        fakes.set_knob(self.env, "containers.json", ["personal-planner-planner-1"])
        self.only("secrets")
        self.only("cloudflare", cfstub.TOKEN + "\n")
        self.only("website")
        e = self.planner_env()
        hub = self.stub.token_by_name("planner-hub")
        self.assertEqual(e.get("OPS_HUB_URL"), "https://hub.example.com")
        self.assertEqual(e.get("OPS_HUB_ACCESS_CLIENT_ID"), hub["client_id"])
        self.assertEqual(e.get("OPS_HUB_ACCESS_CLIENT_SECRET"), hub["secret"])
        self.assertEqual(e.get("APP_URL"), "https://golem.example.com")
        self.assertEqual(e.get("ACCESS_AUD"), cfstub.aud("golem"))
        self.assertEqual(e.get("ACCESS_TEAM_DOMAIN"), cfstub.TEAM)
        self.assertEqual(e.get("CONCIERGE_URL"), "https://concierge.example.com")
        self.assertTrue(e.get("CONCIERGE_ACCESS_CLIENT_SECRET"))
        self.assertEqual(e.get("REPLAN_SECRET"), self.secrets_env()["REPLAN_SECRET"])
        self.assertEqual(e.get("GOOGLE_CLIENT_ID"), "keepid")
        self.assert_rerun_changes_nothing("--only", "website")
        for t in fakes.leak_texts(self.env, self.outs):
            self.assertNotIn(hub["secret"], t)

    def test_AC_1_4_email_rerun_changes_nothing_even_without_state(self):
        self.email_setup()
        self.only("email", "y\n")
        n = len(self.argvs())
        self.assertEqual(len(self.d1_writes()), 1)
        os.remove(os.path.join(self.env["HOME"], ".config", "ops", "setup.state"))
        self.only("email", "y\n")
        self.assertEqual(self.d1_writes(n), [])

    # ---- AC-2.6 ----
    def test_AC_2_6_website_env_filled_from_names_keeping_values(self):
        self.prep("store")
        envp = fakes.code(self.env, "personal-planner", ".env")
        original = "APP_URL=https://old.example\nGOOGLE_CLIENT_ID=keepid\nEXTRA=x\n"
        with open(envp, "w") as f:
            f.write(original)
        fakes.set_knob(self.env, "containers.json", ["personal-planner-planner-1"])
        self.only("secrets")
        self.only("cloudflare", cfstub.TOKEN + "\n")
        self.only("website", WEB_STDIN)
        e = self.planner_env()
        self.assertEqual(e["APP_URL"], "https://old.example")
        self.assertEqual(e["GOOGLE_CLIENT_ID"], "keepid")
        self.assertEqual(e["EXTRA"], "x")
        self.assertEqual(e["ACCESS_TEAM_DOMAIN"], cfstub.TEAM)
        self.assertEqual(e["ACCESS_AUD"], cfstub.aud("golem"))
        self.assertEqual(e["CONCIERGE_URL"], "https://concierge.example.com")
        self.assertEqual(e["REPLAN_SECRET"], self.secrets_env()["REPLAN_SECRET"])
        self.assertEqual(e["GOOGLE_CLIENT_SECRET"], "gsecret-SENTINEL")
        self.assertEqual(e["ALLOWED_EMAILS"], "me@example.com")
        self.assertTrue(e["TOKEN_ENCRYPTION_KEY"])
        self.assertFalse(e.get("GOOGLE_PICKER_API_KEY"))
        self.assertEqual(fakes.mode(envp), 0o600)
        d = os.path.dirname(envp)
        baks = [n for n in os.listdir(d) if re.match(r"^\.env\.bak-\d{8}", n)]
        self.assertTrue(baks)
        contents = []
        for n in baks:
            self.assertEqual(fakes.mode(os.path.join(d, n)), 0o600)
            with open(os.path.join(d, n)) as f:
                contents.append(f.read())
        self.assertIn(original, contents)
        cs = self.argvs()
        tag = [i for i, c in enumerate(cs) if c[:2] == ["docker", "tag"] and c[-1] == "planner-rollback"]
        up = [i for i, c in enumerate(cs) if c[:2] == ["docker", "compose"] and "--build" in c]
        self.assertTrue(tag and up and tag[0] < up[0], cs)
        self.assert_rerun_changes_nothing("--only", "website")
        for t in fakes.leak_texts(self.env, self.outs):
            self.assertNotIn("gsecret-SENTINEL", t)

    def website_ready(self):
        self.prep("store")
        with open(fakes.code(self.env, "personal-planner", ".env"), "w") as f:
            f.write("GOOGLE_CLIENT_ID=keepid\n")
        fakes.set_knob(self.env, "containers.json", ["personal-planner-planner-1"])
        self.only("secrets")
        self.only("cloudflare", cfstub.TOKEN + "\n")

    def probes(self, n=0):
        return [c for c in self.argvs()[n:] if c[0] == "curl" and "-w" in c]

    def test_AC_4_1_rebuild_then_golem_redirect_and_health_are_checked(self):
        self.website_ready()
        self.only("website", WEB_STDIN)
        cs = self.argvs()
        up = [i for i, c in enumerate(cs) if c[:2] == ["docker", "compose"] and "--build" in c]
        golem = [i for i, c in enumerate(cs) if c[0] == "curl" and any("golem.example.com" in x for x in c)]
        health = [i for i, c in enumerate(cs) if c[0] == "curl" and any("/api/health" in x for x in c)]
        self.assertEqual(len(up), 1, cs)
        self.assertTrue(golem and health, cs)
        self.assertGreater(min(golem), up[0])
        self.assertGreater(min(health), up[0])

    def test_AC_4_2_health_404_is_skipped_with_a_note(self):
        self.website_ready()
        fakes.set_knob(self.env, "http.json", {"/api/health": 404})
        p = self.only("website", WEB_STDIN)
        self.assertIn("no /api/health", p.stdout)

    def test_AC_4_3_golem_without_the_access_redirect_fails(self):
        self.website_ready()
        fakes.set_knob(self.env, "http.json", {"golem.example.com": 200})
        p = self.only("website", WEB_STDIN, rc=1)
        self.assertIn("Access", p.stdout + p.stderr)

    def test_AC_4_3_unhealthy_container_fails(self):
        self.website_ready()
        fakes.set_knob(self.env, "http.json", {"/api/health": 500})
        p = self.only("website", WEB_STDIN, rc=1)
        self.assertIn("/api/health", p.stdout + p.stderr)

    def test_AC_4_4_unchanged_env_is_not_rebuilt_or_rechecked(self):
        self.website_ready()
        self.only("website", WEB_STDIN)
        n = len(self.argvs())
        self.assert_rerun_changes_nothing("--only", "website")
        self.assertFalse([c for c in self.argvs()[n:] if c[:2] == ["docker", "compose"]])

    def test_AC_4_3_failed_check_is_retried_without_a_rebuild(self):
        self.website_ready()
        fakes.set_knob(self.env, "http.json", {"golem.example.com": 200})
        self.only("website", WEB_STDIN, rc=1)
        fakes.set_knob(self.env, "http.json", {})
        n = len(self.argvs())
        self.only("website")
        self.assertFalse([c for c in self.argvs()[n:] if c[:2] == ["docker", "compose"]])
        self.assertTrue(self.probes(n))

    # ---- AC-2.7 ----
    def test_AC_2_7_hub_secrets_backup_deploy_once(self):
        self.prep("store", "secrets", "cloudflare")
        self.only("hub", "y\n")
        w = fakes.wrangler_secrets(self.env)
        s = self.secrets_env()
        for n in GEN:
            self.assertEqual(w[n], s[n], n)
        self.assertEqual(w["ACCESS_AUD"], cfstub.aud("ops-hub"))
        cs = self.argvs()
        idx = lambda pre: next(i for i, c in enumerate(cs) if c[:len(pre)] == pre)
        self.assertLess(idx(["npx", "wrangler", "d1", "export"]), idx(["npx", "wrangler", "d1", "migrations", "apply"]))
        self.assertLess(idx(["npx", "wrangler", "d1", "migrations", "apply"]), idx(["npx", "wrangler", "deploy"]))
        self.assertTrue(any(c[0] == "curl" and any("/health" in x for x in c) for c in cs))
        for c in cs:
            if c[:3] == ["npx", "wrangler", "secret"]:
                self.assertEqual(len(c), 5, c)   # npx wrangler secret put NAME: the value only on stdin
        self.assert_rerun_changes_nothing("--only", "hub")

    def test_hub_installs_the_backup_timer_when_it_is_off(self):
        self.prep("store", "secrets", "cloudflare")
        self.only("hub", "y\n")
        self.assertEqual(len([c for c in self.argvs() if c[0] == "ops-hub-backup-install"]), 1)
        fakes.set_knob(self.env, "units.json", fakes.SYSTEM_UNITS)
        n = len(self.argvs())
        self.only("hub")
        self.assertEqual([c for c in self.argvs()[n:] if c[0] == "ops-hub-backup-install"],
                         [["ops-hub-backup-install"]])
        self.assertNotIn(["npx", "wrangler", "deploy"], self.argvs()[n:])
        self.assert_rerun_changes_nothing("--only", "hub")

    def test_hub_without_the_install_script_is_a_note_not_a_failure(self):
        self.prep("store", "secrets", "cloudflare")
        os.remove(fakes.code(self.env, "ops-hub", "scripts", "install-backup-timer.sh"))
        p = self.only("hub", "y\n")
        self.assertIn("install-backup-timer.sh is missing", p.stdout)
        self.assertFalse([c for c in self.argvs() if c[0] == "ops-hub-backup-install"])

    def test_system_units_off_fail_with_the_sudo_command(self):
        self.prep("store", "cloudflare")
        fakes.set_knob(self.env, "units.json", ["docker.service", "containerd.service"])
        p = self.only("qol-agents", PC_STDIN, rc=1)
        self.assertIn("fix: run: sudo systemctl enable --now cloudflared.service", p.stdout)
        self.assertFalse([c for c in self.argvs() if c[0] == "sudo" or c[1:2] == ["enable"] and
                          "cloudflared.service" in c])

    def test_website_needs_docker_enabled_at_boot(self):
        fakes.set_knob(self.env, "units.json", ["cloudflared.service"])
        self.prep("store", "secrets", "cloudflare")
        p = self.only("website", "cid-1\n" + WEB_STDIN, rc=1)
        self.assertIn("fix: run: sudo systemctl enable --now docker.service containerd.service", p.stdout)

    TOML = ('name = "ops-hub"\n\n# Morning summary email: uncomment, then deploy.\n# [[send_email]]\n'
            '# name = "SUMMARY"\n# destination_address = "me@example.com"\n\n[vars]\nA = "1"\n')

    def email_setup(self):
        self.stub.addresses.append({"id": "addr0", "email": "me@example.com", "verified": "2026-11-26T00:00:00Z"})
        self.prep("store", "secrets", "cloudflare")
        self.only("hub", "y\n")
        self.toml = fakes.code(self.env, "ops-hub", "wrangler.toml")
        with open(self.toml, "w") as f:
            f.write(self.TOML)

    def d1_writes(self, since=0):
        return [c for c in self.argvs()[since:] if c[:4] == ["npx", "wrangler", "d1", "execute"] and "--command" in c
                and not c[c.index("--command") + 1].lstrip().upper().startswith("SELECT")]

    def test_AC_1_1_email_yes_uncomments_deploys_and_sets_email_to_in_d1(self):
        self.email_setup()
        fakes.set_knob(self.env, "d1_kv.json", {"settings": json.dumps({"theme": "dark"})})
        n = len(self.argvs())
        p = self.only("email", "y\n")
        with open(self.toml) as f:
            t = f.read()
        self.assertIn("\n[[send_email]]\nname = \"SUMMARY\"\n", t)
        self.assertIn("# Morning summary email", t)
        cs = self.argvs()[n:]
        self.assertIn(["npx", "wrangler", "deploy"], cs)
        self.assertFalse([c for c in cs if c[:2] == ["ops-hub", "set-setting"]], cs)
        self.assertNotIn("usage:", (p.stdout + p.stderr).lower())
        self.assertEqual(len(self.d1_writes(n)), 1, cs)
        self.assertEqual(fakes.hub_settings(self.env), {"theme": "dark", "email_to": "me@example.com"})
        self.assertFalse([c for c in self.argvs() if c[:2] == ["git", "commit"]])
        self.assert_rerun_changes_nothing("--only", "email")

    def test_AC_5_1_finish_shows_the_email_to_read_from_d1(self):
        self.email_setup()
        self.only("email", "y\n")
        fakes.set_knob(self.env, "d1_kv.json", {"settings": json.dumps({"email_to": "changed@example.com"})})
        p = self.only("finish")
        self.assertRegex(p.stdout, r"(?m)^  email_to +changed@example\.com$")
        self.assertNotIn("me@example.com", p.stdout)

    def test_AC_5_2_finish_without_the_summary_email_prints_no_address(self):
        self.email_setup()
        self.only("email", "n\n")
        n = len(self.argvs())
        p = self.only("finish")
        self.assertNotRegex(p.stdout, r"(?m)^  email_to")
        self.assertFalse([c for c in self.argvs()[n:] if c[:3] == ["npx", "wrangler", "d1"]])

    def test_AC_5_2_finish_survives_an_unreadable_d1(self):
        self.email_setup()
        self.only("email", "y\n")
        fakes.set_knob(self.env, "fail.json", [["npx", "wrangler", "d1", "execute"]])
        p = self.only("finish")
        self.assertRegex(p.stdout, r"(?m)^  email_to +unknown")
        self.assertNotIn("me@example.com", p.stdout)

    def test_AC_1_1_email_to_is_the_chosen_verified_address(self):
        self.email_setup()
        self.stub.addresses.append({"id": "addr1", "email": "second@example.com", "verified": "2026-11-26T00:00:00Z"})
        self.only("email", "y\nsecond@example.com\n")
        self.assertEqual(fakes.hub_settings(self.env), {"email_to": "second@example.com"})

    def test_AC_1_2_email_to_already_set_is_not_written_again(self):
        self.email_setup()
        fakes.set_knob(self.env, "d1_kv.json", {"settings": json.dumps({"email_to": "me@example.com", "x": 1})})
        n = len(self.argvs())
        self.only("email", "y\n")
        self.assertEqual(self.d1_writes(n), [])
        self.assertEqual(fakes.hub_settings(self.env), {"email_to": "me@example.com", "x": 1})

    def test_AC_1_5_email_step_fails_when_the_hub_d1_cannot_be_read(self):
        self.email_setup()
        fakes.set_knob(self.env, "fail.json", [["npx", "wrangler", "d1", "execute"]])
        p = self.only("email", "y\n", rc=None)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(fakes.state(self.env).get("email_to_set"), None)

    def test_AC_2_3_email_no_leaves_the_hub_alone(self):
        self.email_setup()
        n = len(self.argvs())
        self.only("email", "n\n")
        with open(self.toml) as f:
            self.assertEqual(f.read(), self.TOML)
        cs = self.argvs()[n:]
        self.assertNotIn(["npx", "wrangler", "deploy"], cs)
        self.assertFalse([c for c in cs if c[:2] == ["ops-hub", "set-setting"]])
        self.assertEqual(self.d1_writes(n), [])
        self.assert_rerun_changes_nothing("--only", "email")

    def legacy_checkout(self, url):
        old, new = fakes.code(self.env, "ops-pc-agents"), fakes.code(self.env, "ops-qol-agents")
        fakes._make_repo("ops-qol-agents", old)
        with open(os.path.join(old, ".git", "origin_url"), "w") as f:
            f.write(url + "\n")
        return old, new

    def origin(self, path):
        with open(os.path.join(path, ".git", "origin_url")) as f:
            return f.read().strip()

    def test_repos_moves_the_old_ops_pc_agents_checkout_and_pc_agents_still_names_the_step(self):
        self.only("github", NAME_EMAIL)
        old, new = self.legacy_checkout("git@github.com:%s/ops-pc-agents.git" % fakes.OWNER)
        self.only("repos")
        self.assertTrue(os.path.isdir(new) and not os.path.islink(new))
        self.assertTrue(os.path.islink(old))
        self.assertEqual(os.path.realpath(old), os.path.realpath(new))
        self.assertEqual(self.origin(new), "git@github.com:%s/ops-qol-agents.git" % fakes.OWNER)
        self.assertFalse([c for c in self.argvs() if c[:3] == ["gh", "repo", "clone"] and "ops-qol-agents" in c[3]])
        self.assert_rerun_changes_nothing("--only", "repos")
        for old_name in ("--only", "--from"):
            p = self.run_setup(old_name, "pc-agents", "--dry-run")
            self.assertRegex(p.stdout, r"\] qol-agents: ")

    def test_repos_leaves_both_checkouts_when_both_exist_and_warns_naming_both(self):
        self.only("github", NAME_EMAIL)
        old, new = self.legacy_checkout("https://github.com/%s/ops-pc-agents.git" % fakes.OWNER)
        fakes._make_repo("ops-qol-agents", new)
        p = self.only("repos")
        self.assertTrue(os.path.isdir(old) and not os.path.islink(old))
        self.assertEqual(self.origin(old), "https://github.com/%s/ops-pc-agents.git" % fakes.OWNER)
        warn = [ln for ln in p.stdout.splitlines() if "warning" in ln]
        self.assertEqual(len(warn), 1, p.stdout)
        self.assertIn(old, warn[0])
        self.assertIn(new, warn[0])

    def test_pc_checks_fall_back_to_the_legacy_dirs_and_keychain_service(self):
        self.prep("store", "cloudflare", "qol-agents")
        home = self.env["HOME"]
        for base in (".config", os.path.join(".local", "share")):
            os.rename(os.path.join(home, base, "ops-qol-agents"), os.path.join(home, base, "ops-pc-agents"))
        kc = os.path.join(self.env["FAKE_DIR"], "keychain.json")
        with open(kc) as f:
            data = json.load(f)
        data = {k.replace("service/ops-qol-agents/", "service/ops-pc-agents/"): v for k, v in data.items()}
        with open(kc, "w") as f:
            json.dump(data, f)
        p = self.run_setup("--only", "qol-agents", "--dry-run")
        self.assertRegex(p.stdout, r"\] qol-agents: .*done", p.stdout)
        self.assertFalse(os.path.exists(os.path.join(home, ".config", "ops-qol-agents")))

    def test_AC_2_7_pc_agents_install_aud_and_signins(self):
        self.prep("store", "cloudflare")
        self.only("qol-agents", PC_STDIN)
        ce = read_env(os.path.join(self.env["HOME"], ".config", "ops-qol-agents", "concierge.env"))
        self.assertEqual(ce["OPS_PC_CONCIERGE_AUD"], cfstub.aud("ops-pc concierge"))
        self.assertEqual(ce["OPS_PC_ACCESS_TEAM"], "team-test")
        installs = [c for c in self.argvs() if c[0] == "ops-qol-agents-install"]
        self.assertEqual(len(installs), 2, installs)
        self.assertEqual(installs[0][1:3], ["--lane", "personal"])
        self.assert_rerun_changes_nothing("--only", "qol-agents")

    def dropin(self):
        home = self.env["HOME"]
        d = os.path.join(home, ".config", "systemd", "user", "ops-pc-concierge.service.d")
        return os.path.join(d, "token.conf"), os.path.join(home, ".config", "ops", "claude-token.env")

    def test_AC_3_1_concierge_restarted_after_install_and_answers_401(self):
        self.prep("store", "cloudflare")
        self.only("qol-agents", PC_STDIN)
        cs = self.argvs()
        inst = [i for i, c in enumerate(cs) if c[0] == "ops-qol-agents-install"]
        rst = [i for i, c in enumerate(cs) if c[:2] == ["systemctl", "restart"] and "ops-pc-concierge" in c]
        self.assertTrue(rst, cs)
        self.assertGreater(rst[0], inst[-1])
        probes = [c for c in cs if c[0] == "curl" and any("127.0.0.1:8788" in x for x in c)]
        self.assertTrue(probes, cs)
        self.assertGreater(cs.index(probes[-1]), rst[0])

    def test_AC_3_2_concierge_not_answering_401_fails_with_a_fix(self):
        self.prep("store", "cloudflare")
        fakes.set_knob(self.env, "http.json", {"127.0.0.1:8788": 500})
        p = self.only("qol-agents", PC_STDIN, rc=1)
        self.assertIn("journalctl --user -u ops-pc-concierge", p.stdout + p.stderr)

    def test_AC_3_3_stale_dropin_removed_on_yes_and_asked_once(self):
        self.prep("store", "cloudflare")
        conf, envf = self.dropin()
        for f in (conf, envf):
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "w") as fh:
                fh.write("CLAUDE_CODE_OAUTH_TOKEN=sk-ant-SENTINELdropin\n")
        n = len(self.argvs())
        p = self.only("qol-agents", "y\n" + PC_STDIN)
        self.assertFalse(os.path.exists(conf))
        self.assertFalse(os.path.exists(envf))
        self.assertIn(["systemctl", "daemon-reload"], self.argvs()[n:])
        rst = [c for c in self.argvs()[n:] if c[:2] == ["systemctl", "restart"]]
        self.assertTrue(rst)
        for t in (p.stdout, p.stderr):
            self.assertNotIn("SENTINELdropin", t)

    def test_AC_3_3_stale_dropin_kept_on_no_and_not_asked_again(self):
        self.prep("store", "cloudflare")
        conf, envf = self.dropin()
        for f in (conf, envf):
            os.makedirs(os.path.dirname(f), exist_ok=True)
            with open(f, "w") as fh:
                fh.write("x\n")
        self.only("qol-agents", "n\n" + PC_STDIN)
        self.assertTrue(os.path.exists(conf) and os.path.exists(envf))
        p = self.assert_rerun_changes_nothing("--only", "qol-agents")
        self.assertNotIn("Remove", p.stdout)
        self.assertTrue(os.path.exists(conf) and os.path.exists(envf))

    def test_AC_3_4_done_pc_agents_is_not_restarted_again(self):
        self.prep("store", "cloudflare")
        self.only("qol-agents", PC_STDIN)
        n = len(self.argvs())
        self.assert_rerun_changes_nothing("--only", "qol-agents")
        self.assertFalse([c for c in self.argvs()[n:] if c[:2] == ["systemctl", "restart"]])

    def test_AC_2_7_coding_runs_install_without_kit_and_linger(self):
        self.prep()
        self.only("coding")
        ins = [c for c in self.argvs() if c[0] == "ops-controller-install"]
        self.assertEqual(ins, [["ops-controller-install", "--lane", "personal"]])
        self.assertIn(["loginctl", "enable-linger", "tester"], self.argvs())
        self.assert_rerun_changes_nothing("--only", "coding")

    # ---- AC-2.9 ----
    def test_AC_2_9_webhook_created_once_per_repo_secret_on_stdin(self):
        self.prep("store", "secrets")
        with open(os.path.join(self.env["HOME"], ".config", "ops", "setup.state"), "a") as f:
            f.write("hub_owner=yes\n")
        self.only("webhook")
        hs = fakes.hooks(self.env)
        secret = self.secrets_env()["GITHUB_WEBHOOK_SECRET"]
        for r in ("ops-controller", "ops-hub", "ops-qol-agents", "personal-planner"):
            got = hs.get(fakes.OWNER + "/" + r, [])
            self.assertEqual(len(got), 1, r)
            self.assertEqual(got[0]["config"]["url"], "https://hub.example.com/p/github")
            self.assertEqual(got[0]["config"]["secret"], secret)
            self.assertEqual(got[0]["config"]["content_type"], "json")
            self.assertEqual(got[0]["events"], ["pull_request"])
        self.assert_rerun_changes_nothing("--only", "webhook")
        for t in fakes.leak_texts(self.env, self.outs):
            self.assertNotIn(secret, t)

    # ---- AC-2.10 ----
    def test_AC_2_10_work_lane_user_only_full_run(self):
        p = fakes.run(self.env, "--lane", "work", "--user-only",
                      stdin=NAME_EMAIL + "acme/app\n" + fakes.TOKEN_TEXT + "\n" + "tester-dev\n")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        cs = self.argvs()
        self.assertIn(["ops-controller-install", "--lane", "work", "--user-only"], cs)
        self.assertIn(["gh", "repo", "clone", "acme/app", fakes.code(self.env, "app")], cs)
        self.assertFalse(os.path.exists(fakes.code(self.env, "ops-hub")))
        self.assertFalse([r for r in self.stub.requests])
        self.assertEqual(fakes.keychain(self.env)[CLAUDE_KEY], fakes.TOKEN_TEXT)
        for s in ("cloudflare", "qol-agents", "website", "hub", "webhook", "google", "email", "secrets"):
            self.assertRegex(p.stdout, r"(?m)^\[\s*\d+/\d+\] %s: skipped" % s)
        self.outs += [p.stdout, p.stderr]
        self.assert_rerun_changes_nothing("--lane", "work", "--user-only")

    # ---- --github and the work-lane webhook ----
    def work(self, *args, stdin="", rc=0):
        return self.run_setup("--lane", "work", "--user-only", *args, stdin=stdin, rc=rc)

    def test_github_flag_reaches_install_in_both_lanes(self):
        self.prep()
        self.run_setup("--only", "coding", "--github", "acme/*=tester-dev", "--github=acme/app=tester2")
        ins = [c for c in self.argvs() if c[0] == "ops-controller-install"]
        self.assertEqual(ins[-1], ["ops-controller-install", "--lane", "personal", "--github", "acme/*=tester-dev",
                                   "--github", "acme/app=tester2"])
        self.work("--only", "coding", "--github", "acme/*=tester-dev")
        ins = [c for c in self.argvs() if c[0] == "ops-controller-install"]
        self.assertEqual(ins[-1], ["ops-controller-install", "--lane", "work", "--user-only", "--github",
                                   "acme/*=tester-dev"])

    def test_github_flag_shows_in_the_plan(self):
        p = self.run_setup("--dry-run", "--only", "coding", "--github", "acme/*=tester-dev")
        self.assertIn("--github acme/*=tester-dev", p.stdout)

    def test_bad_github_value_exits_2(self):
        for bad in ("acme", "acme/app", "acme/app=", "acme/app=-bad", "a b/c=x", "--github"):
            args = ("--github", bad) if bad != "--github" else ("--github",)
            p = self.run_setup("--dry-run", *args, rc=2)
            self.assertIn("--github", p.stderr)

    def test_work_lane_webhook_prints_the_manual_step_per_repo_and_no_secret(self):
        ops = os.path.join(self.env["HOME"], ".config", "ops")
        os.makedirs(ops, exist_ok=True)
        with open(os.path.join(ops, "secrets.env"), "w") as f:
            f.write("GITHUB_WEBHOOK_SECRET=hooksecret-SENTINEL\n")
        self.work("--only", "github", stdin=NAME_EMAIL)
        self.work("--only", "repos", stdin="acme/app acme/lib\n")
        p = self.work("--only", "webhook")
        self.assertRegex(p.stdout, r"(?m)^\[\s*\d+/\d+\] webhook: skipped")
        for r in ("acme/app", "acme/lib"):
            self.assertIn("https://github.com/%s/settings/hooks/new" % r, p.stdout)
        for w in ("https://hub.example.com/p/github", "application/json", "Pull requests", "GITHUB_WEBHOOK_SECRET",
                  "marks a job done"):
            self.assertIn(w, p.stdout)
        self.assertNotIn("hooksecret-SENTINEL", p.stdout + p.stderr)
        self.assertFalse([c for c in self.argvs() if c[:2] == ["gh", "api"] and "hooks" in " ".join(c)])

    # ---- AC-2.8 ----
    def test_AC_2_8_full_run_then_rerun_changes_nothing_and_leaks_nothing(self):
        self.stub.addresses.append({"id": "addr0", "email": "me@example.com", "verified": "2026-11-26T00:00:00Z"})
        stdin = (NAME_EMAIL + fakes.TOKEN_TEXT + "\n" + cfstub.TOKEN + "\n" + PC_STDIN + "gid-1\n" + WEB_STDIN
                 + "y\n" + "done\n" + "tester-dev\n" + "n\n")   # hub owner, Google URIs done, device id, no summary email
        p = self.run_setup(stdin=stdin)
        self.assertIn("summary", p.stdout)
        rows = re.findall(r"(?m)^  ([a-z-]+) +(done|skipped|needs you.*)$", p.stdout)
        self.assertGreaterEqual(len(rows), 15, p.stdout)
        for step, st in rows:
            self.assertIn(st.split(":")[0], ("done", "skipped"), "%s %s\n%s" % (step, st, p.stdout))
        self.assert_rerun_changes_nothing()
        values = [fakes.TOKEN_TEXT, cfstub.TOKEN, "gsecret-SENTINEL", "csecret-SENTINEL"] + self.stub.issued
        values += [self.secrets_env()[n] for n in GEN]
        values.append(self.planner_env()["TOKEN_ENCRYPTION_KEY"])
        for t in fakes.leak_texts(self.env, self.outs):
            for v in values:
                self.assertNotIn(v, t)


if __name__ == "__main__":
    unittest.main()
