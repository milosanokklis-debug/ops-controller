"""`opsctl job followup`: what must never reach a public page, and what happens when GitHub cannot take a finding."""
import json
import time
import unittest
from unittest import mock

from opsctl import settings
from tests.test_followup import ARGS, FP, OTHER, PR, PROOF, Case, FakeGitHub

NOT_FILED = "not filed on GitHub: "
LEAKS = {
    "github token": "ghp_" + "a1B2" * 9,
    "coloured token": "\x1b[31mghp_" + "c3D4" * 9 + "\x1b[0m",
    "aws key": "AKIA" + "ABCD1234" * 2,
    "slack token": "xoxb" + "-123456-abcdef",
    "jwt": "eyJhbGciOi.eyJzdWIiOi.c2lnbmF0dXJl",
    "assigned secret": "API_TOKEN=hunter2hunter2",
    "quoted secret": 'password = "correct horse battery"',
    "go assignment": 'token := "hunter2hunter2"',
    "ruby hash": "password => 'hunter2hunter2'",
    "passwd": "passwd=" + "hunter2hunter2",
    "pwd": "pwd: hunter2hunter2",
    "curl login": "curl -u admin:hunter2hunter2",
    "stripe key": "sk_" + "live_hunter2hunter2hunter2",
    "long curl login": "curl --user admin:hunter2hunter2",
    "joined curl login": "curl -uadmin:hunter2hunter2",
    "sshpass": "sshpass -p hunter2hunter2 ssh box",
    "mysql login": "mysql -u root -phunter2hunter2",
    "stripe webhook secret": "whsec_hunter2hunter2hunter2",
    "discord webhook": "https://discord.com/api/webhooks/123/hunter2hunter2",
    "telegram bot": "https://api.telegram.org/bot123456:hunter2hunter2/getMe",
    "signed url": "https://b.s3.amazonaws.com/f?X-Amz-Signature=hunter2hunter2&a=1",
    "password of several words": "password: correct horse battery",
    "url login with an at sign": "postgres://u:hunter2@hunter2@db:5432/x",
    "authorization header": "Authorization: Basic hunter2hunter2",
    "other authorization scheme": "Authorization: ApiKey hunter2hunter2",
    "authorization without a digit": "Authorization: SSWS correcthorsebattery",
    "short basic login": "curl -H 'Authorization: Basic " + "dXNlcjpwYXNz'",
    "authorization token": "Authorization: token battery",
    "aws authorization": "Authorization: AWS4-HMAC-SHA256 Credential=AK/x, Signature=hunter2hunter2",
    "numbered key body": "  12: " + "MIIEowIBAAKCAQEA" * 4 + "\n  13: MIIEshort==",
    "grep of a key body": "k.pem:12:" + "MIIEowIBAAKCAQEA" * 4 + "\r\nk.pem:13:MIIEshort==",
    "quoted key body": '"' + "MIIEowIBAAKCAQEA" * 4 + '"',
    **{"key body in " + s: s.replace("K", "MIIEowIBAAKCAQEA" * 4) for s in (
        "`K`", "(K)", "[K]", "<k>K</k>", "K.", "K, then", "K;", "|K|", "12|K", "-K", "x=K")},
    "authorization subscript": 'headers["Authorization"] = "token battery"',
    "cookie value": "session_cookie = 'horse'",
    "cut key body": "log\n" + "MIIEowIBAAKCAQEA" * 4 + "\nMIIEshort==",
    "cookie": "Cookie: a=1; session=hunter2hunter2",
    "slack webhook": "https://hooks.slack.com/services/T0/B0/hunter2hunter2",
    "aws config line": "aws_secret_access_key hunter2hunter2hunter2",
    "flag secret": "--password hunter2hunter2",
    "url login": "https://bob:hunter2hunter2@git.example.com/x",
    "key body": "MIIEabcdef\n-----END RSA PRIVATE KEY-----",
    "env pass": "DB_PASS=hunter2hunter2",
    "yaml pass": "SMTP_PASS: hunter2hunter2",
    "bare pass": "pass: hunter2hunter2",
    "dashed pass": "db-pass := hunter2hunter2",
    "ruby pass": "redis_pass => 'hunter2hunter2'",
    "camel case pass": "dbPass = hunter2hunter2",
    "assigned upper case pass": "PASS=hunter2hunter2",
    "joined pass": "userpass=hunter2hunter2",
    "joined upper case pass": "DBPASS=hunter2hunter2",
    "xml password": "<db.password>hunter2hunter2</db.password>",
    "suffixed pass": "DB_PASS_PROD=hunter2hunter2",
    "numbered pass": "pass1: hunter2hunter2",
    "make default": "DB_PASS ?= hunter2hunter2",
    "upper case pass without a space": "PASS:hunter2hunter2",
    "yaml block password": "password: |\n  correct horse battery\n  hunter2",
    "yaml folded token": "token: >-\n    hunter2hunter2",
    "wrapped password": "PASSWORD = (\n    'hunter2hunter2')",
    "kubernetes password": "- name: DB_PASSWORD\n  value: hunter2hunter2",
    "json name and value": '{"name":"DB_PASSWORD","value":"hunter2hunter2"}',
    "keystore password of several words": "KEYSTORE_PASSWORD=correct horse battery",
    "secret password with a quote": 'SECRET_PASSWORD=Ab9"hunter2',
    "json key and value": '{"key": "DB_PASSWORD", "value": "hunter2hunter2"}',
    "xml named password": '<property name="db.password">hunter2hunter2</property>',
    "xml name and value": '<add name="password" value="hunter2hunter2"/>',
    "netrc": "machine x login someone password hunter2",
    "flag with a spaced equals sign": "--passwd = hunter2",
    "docker login": "docker login -u someone -p hunter2",
    "sql password": "CREATE USER x IDENTIFIED BY 'hunter2'",
    "pw": "pw=hunter2",
    "passcode": "passcode: hunter2",
    "password with an escaped quote": '"password": "ab\\"hunter2"',
    "password with an open quote": 'password = "correct horse',
    "yaml block after a blank line": "password: |\n\n  hunter2",
    "xml entry": '<entry key="password">hunter2</entry>',
    "constant": 'define("DB_PASSWORD", "hunter2");',
    "password call": 'setPassword("hunter2")',
    "groovy password": "storePassword 'hunter2'",
    "python fallback": 'SECRET_KEY = os.environ.get("SECRET_KEY", "hunter2-insecure")',
    "javascript fallback": "const secret = process.env.JWT_SECRET || 'hunter2'",
    "nullish fallback": 'token: env.API_TOKEN ?? "hunter2",',
    "redis login": "redis-cli -h db -a hunter2",
    "redis config": "requirepass hunter2",
    "mongo login": "mongosh -u root -p hunter2",
    "typed python secret": 'SECRET_KEY: str = "hunter-horse"',
    "typed javascript key": "const apiKey: string = 'hunter-horse'",
    "bytes secret": 'SECRET_KEY = b"hunter-horse"',
    "env default": 'os.environ.setdefault("SECRET_KEY", "hunter2hunter2")',
    "returned fallback": 'return os.getenv("API_KEY", "hunter2hunter2")',
    "go secret": 'var token string = "hunter2hunter2"',
    "helper call": 'client.set_token(timeout=3, value="hunter2hunter2")',
    "list of keys": 'API_KEY = ["hunter-horse"]',
    "json list of keys": '{"api_keys": ["hunter-horse", "horse"]}',
    "docker short password": "ENV DB_PASSWORD hunter2",
    "credentials": "CREDENTIALS=hunter2",
    "session id": "sessionid=hunter2",
    "npm auth": "//registry.npmjs.org/:_auth=hunter2",
    "docker auth": '"auth": "hunter2"',
    "env secret of several words": "JWT_SECRET=" + "correct horse battery",
    "xml attribute password": '<add key="DbPassword" value="hunter2hunter2"/>',
    "docker password": "ENV DB_PASSWORD hunter2hunter2hunter2",
    "xml pwd": "<pwd>hunter2hunter2</pwd>",
    "xml passwd": "<passwd type='x'>hunter2hunter2</passwd>",
    "xml cdata": "<password><![CDATA[hunter2hunter2]]></password>",
    "hugging face token": "hf_" + "hunter2" * 5,
    "digitalocean token": "dop_v1_" + "hunter2" * 5,
    "shopify token": "shpat_" + "hunter2" * 5,
    "pypi token": "pypi-" + "hunter2" * 5,
    "json pass": '{"pass": "hunter2hunter2"}',
    "pass of several words": "DB_PASS: correct horse battery",
    "pass subscript": 'os.environ["DB_PASS"] = "hunter2hunter2"',
    "password subscript": "config['password'] = 'hunter2hunter2'",
    "escaped json password": '{\\"password\\": \\"hunter2hunter2\\"}',
    "escaped json token": '{\\"token\\": \\"hunter2hunter2\\"}',
    "flag pass": "--db-pass hunter2hunter2",
    "flag passphrase": "--passphrase hunter2hunter2",
    "google oauth token": "ya29." + "hunter2hunter2_x-y",
    "sendgrid key": "SG." + "hunter2hunter2abc" + "." + "hunter2hunter2abcdef",
    "age key": "AGE-SECRET-" + "KEY-1HUNTER2HUNTER2HUNTER2",
    "email": "jane.doe@example.com",
    "ipv4": "192.168.7.21",
    "ipv6": "fe80::1c2d:3e4f",
    "ipv6 with colon": "addr:2001:db8::7: refused",
    "home folder": "/home/jane/code/app",
    "moved home folder": "/var/home/jane/code/app",
    "home folder as a project name": "~/.claude/projects/-home-jane-code-app",
    "mac home folder": "/Users/jane/code/app",
    "file url": "file:///home/jane/x",
    "windows home folder": "C:\\Users\\jane\\app",
    "windows home folder with a space": "C:\\Users\\Jane Smith\\app",
    "hostname": "on zeebox: failed",
    "full hostname": "zeebox.lan.example.net",
    "tailnet": "app.tail1234.ts.net",
    "mdns": "printer.local:631",
    "hub host": "https://HUB.example.org/jobs",
    "planner host": "plan.example.org",
}
GONE = ("a1B2", "c3D4", "ABCD1234", "xoxb", "eyJ", "hunter2", "horse", "battery", "dXNlcjpwYXNz", "MIIE", "hunter-", "jane", "smith", "192.168", "fe80", "2001:db8",
        "zeebox", "tail1234", "printer", "hub.example", "plan.example", "bob")


class PrivateCase(Case):
    def setUp(self):
        super().setUp()
        p = mock.patch("socket.gethostname", return_value="zeebox")
        p.start()
        self.addCleanup(p.stop)

    def sent(self):
        return json.dumps(self.gh.calls)

    def assert_only_on_the_hub(self, rc, out, *wants):
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.gh.issues, self.gh.advisories), ([], []))
        self.assertIn(NOT_FILED, out)
        self.assertIn("recorded on the hub job", out)
        for want in (ARGS["title"], ARGS["problem"], ARGS["fix"], ARGS["at"], FP, *wants):
            self.assertIn(want, self.logged())


class SecurityTest(PrivateCase):
    def test_public_repo_gets_a_draft_advisory_and_never_an_issue(self):
        rc, out = self.run_(kind="security")
        self.assertEqual((rc, self.gh.issues, self.gh.posts("issues"), self.gh.posts("labels")), (0, [], [], []), out)
        (a,) = self.gh.advisories
        self.assertEqual(a["summary"], ARGS["title"])
        self.assertIn(ARGS["problem"], a["description"])
        self.assertIn("severity", a)
        sent = [a for a in self.gh.posts("security-advisories")[0] if a.startswith("vulnerabilities")]
        self.assertEqual(sent, ["vulnerabilities[][package][ecosystem]=other"],
                         "gh 2.46 makes a second package field a second entry")

    def test_the_line_for_the_pr_tells_nothing_about_a_private_finding(self):
        for _ in ("filed", "duplicate"):
            line = self.run_(kind="security")[1].strip().splitlines()[-1]
            self.assertEqual(line, "- 1 security finding filed privately")
        self.assertIn(self.gh.advisories[0]["html_url"], self.logged())

    def test_an_open_advisory_with_the_marker_is_not_made_again(self):
        self.run_(kind="security")
        for state, count in (("draft", 1), ("triage", 1), ("closed", 2)):
            self.gh.advisories[0]["state"] = state
            rc, out = self.run_(kind="security")
            self.assertEqual((rc, len(self.gh.advisories)), (0, count), (state, out))

    def test_a_failed_advisory_goes_only_to_the_hub(self):
        for method in ("POST", "GET"):
            self.gh = FakeGitHub()
            self.gh.errors[method, "security-advisories"] = "gh: Resource not accessible (HTTP 403)"
            self.assert_only_on_the_hub(*self.run_(kind="security"))
            self.assertEqual(self.gh.posts("issues"), [])

    def test_unknown_or_internal_visibility_never_makes_an_issue(self):
        for visibility in (None, "", "secret-new-kind"):
            self.gh = FakeGitHub(visibility)
            self.assert_only_on_the_hub(*self.run_(kind="security"))
        self.gh = FakeGitHub("internal")
        self.run_(kind="security")
        self.assertEqual((len(self.gh.issues), len(self.gh.advisories)), (0, 1))

    def test_a_private_repo_gets_an_issue_for_a_security_finding_too(self):
        self.gh = FakeGitHub("private")
        out = self.run_(kind="security")[1]
        self.assertEqual((len(self.gh.issues), len(self.gh.advisories)), (1, 0))
        self.assertTrue(out.endswith("\n- 1 security finding filed privately\n"), out)


class FallbackTest(PrivateCase):
    def test_unreadable_repo(self):
        self.gh.errors["GET", "repo"] = "gh: Not Found (HTTP 404)"
        self.assert_only_on_the_hub(*self.run_())

    def test_issues_off_or_no_right_to_label(self):
        for repo in ({"has_issues": False}, {"permissions": {"push": False, "pull": True}}, {"permissions": None}):
            self.gh = FakeGitHub(**repo)
            self.assert_only_on_the_hub(*self.run_())

    def test_refused_calls(self):
        for key in (("POST", "issues"), ("GET", "issues"), ("POST", "labels")):
            self.gh = FakeGitHub()
            self.gh.errors[key] = "gh: Forbidden (HTTP 403)"
            self.assert_only_on_the_hub(*self.run_(), "403")

    def test_a_long_finding_is_kept_whole(self):
        self.gh.errors["GET", "repo"] = "gh: Not Found (HTTP 404)"
        self.run_(problem="x" * 9000 + "THE END")
        self.assertIn("THE END", self.logged())

    def test_a_failed_hub_post_exits_1(self):
        self.gh.errors["GET", "repo"] = "gh: Not Found (HTTP 404)"
        self.w.jobs[self.jid]["holder"] = "someone-else"
        rc, out = self.run_()
        self.assertEqual(rc, 1)
        self.assertNotIn("recorded on the hub job", out)


class CleanTest(PrivateCase):
    def test_nothing_private_reaches_github_from_any_field(self):
        for name, leak in LEAKS.items():
            for kind in ("bug", "security"):
                self.gh = FakeGitHub()
                proof = [dict(PROOF[0], excerpt=leak, command="run " + leak)]
                if not leak.split()[1:]:
                    proof.append({"kind": "link", "url": "https://a.b/" + leak})
                rc, out = self.run_(kind=kind, title="t " + leak, problem="p " + leak, fix="f " + leak, proof=proof)
                self.assertEqual(rc, 0, (name, out))
                self.assertEqual(len(self.gh.issues) + len(self.gh.advisories), 1, name)
                for gone in GONE:
                    self.assertNotIn(gone.lower(), (self.sent() + out).lower(), name)

    def test_the_file_path_is_cleaned_too(self):
        self.run_(at="docs/zeebox.md:3")
        self.assertNotIn("zeebox", self.sent())

    def test_a_token_cut_in_half_by_the_excerpt_limit_is_dropped(self):
        token = "ghp_" + "Q7" * 18
        self.run_(proof=[dict(PROOF[0], excerpt=token + " " + "y" * 580)])
        self.assertNotIn("Q7Q7", self.sent())
        head = "PASSWORD = hunter2hunter2"
        self.run_(fingerprint="f2", proof=[dict(PROOF[0], excerpt=head + "\n" + "y" * (599 - len(head)))])
        self.assertNotIn("hunter2", self.sent())
        self.assertIn("yyy", self.sent())

    def test_a_fingerprint_that_cleaning_would_change_is_refused(self):
        for fp in ("zeebox:bug:x", "10.1.2.3", "a@example.com", "ghp_" + "a" * 36):
            rc, out = self.run_(fingerprint=fp)
            self.assertEqual((rc, self.gh.calls), (2, []), out)

    def test_ordinary_text_stays_as_it_is(self):
        text = ("In src/home/page.tsx:12 `std::vector` at 12:30:45 fails for v1.2.3; see opsctl/hub.py:267 and "
                "settings.local.json, then threading.local() breaks.")
        self.run_(problem=text)
        self.assertIn(text, self.gh.issues[0]["body"])

    def test_words_and_test_output_with_pass_stay_as_they_are(self):
        text = ("PASS: test_x\n--- PASS: TestLogin (0.00s)\n3 passes: ok\npassed: 12\nbypass: the guard is skipped\n"
                "VERDICTS = ('PASS', 'FAIL')\ndef stamp(self, key, value=None)\n"
                "compass=north\nbypass_guard = on\nMSG.first.second\n--bypass-cache now\n"
                "self.tries[key] = 0\nuse <token>/<name>")
        out = self.run_(proof=[dict(PROOF[0], excerpt=text)])[1]
        for line in text.splitlines():
            self.assertIn("    %s\n" % line, self.gh.issues[0]["body"])
        self.assertNotIn("changed to keep", out)

    def test_one_very_long_word_is_cleaned_in_time(self):
        for word in ("key" * 20000, "--" + "key" * 40000, "pass" * 15000, "password" * 8000, "cookie: " * 5000,
                     'the "key"' + " " * 20000 + "x", ":" * 2000, "key=" + "\n" * 30000):
            start = time.process_time()
            self.run_(problem=word)
            self.assertLess(time.process_time() - start, 5, word[:12])

    def test_a_finding_about_authorization_keeps_its_words(self):
        title, text = "Authorization: any user can delete jobs", "Cookie: the HttpOnly flag is missing"
        out = self.run_(title=title, problem=text)[1]
        self.assertEqual(self.gh.issues[0]["title"], title)
        self.assertIn(text, self.gh.issues[0]["body"])
        self.assertNotIn("changed to keep", out)

    def test_the_agent_is_told_which_fields_were_changed(self):
        out = self.run_(title="Fails at 10.1.2.3", fix="ask @octocat", proof=[dict(PROOF[0], excerpt="10.1.2.3")])[1]
        self.assertIn("changed to keep private data out: title, proof\n", out)

    def test_a_dropped_excerpt_of_one_long_line_is_reported(self):
        out = self.run_(proof=[dict(PROOF[0], excerpt="y" * 700)])[1]
        self.assertIn("changed to keep private data out: proof\n", out)
        self.assertIn("[redacted]", self.gh.issues[0]["body"])

    def test_the_pr_of_another_repo_is_not_named_in_the_issue(self):
        self.run_("--repo", OTHER, "--pr", PR)
        self.assertEqual(len(self.gh.issues), 1)
        self.assertNotIn("acct/app", self.sent())

    def test_a_long_path_or_link_is_kept(self):
        path = "app/src/main/java/com/example/myapp/ui/settings/SettingsViewModel.kt:12"
        link = "https://example.com/Docs/reference/android/architecture/components/viewmodel/overview"
        self.run_(at=path, problem="see " + link, fingerprint=path)
        self.assertIn(path, self.gh.issues[0]["body"])
        self.assertIn(link, self.gh.issues[0]["body"])

    def test_nobody_is_mentioned(self):
        self.run_(problem="ask @octocat about it")
        self.assertNotIn("@octocat", self.sent())

    def test_unreadable_settings_stop_the_filing(self):
        with mock.patch("opsctl.settings.load", side_effect=settings.SettingsError("bad")):
            rc, out = self.run_("--repo", OTHER)
        self.assertEqual((rc, self.gh.calls), (2, []), out)

    def test_an_unknown_hub_address_stops_the_filing(self):
        for url in ("", "http://hub.example.org"):
            self.extra_env = {"OPS_HUB_URL": url}
            rc, out = self.run_()
            self.assertEqual((rc, self.gh.calls), (2, []), out)


if __name__ == "__main__":
    unittest.main()
