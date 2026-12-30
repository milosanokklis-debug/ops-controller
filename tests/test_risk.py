"""Which PRs of an AI-managed project are risky (opsctl/risk.py), and the one read of a PR's changed files per head."""
import json
import time
import unittest

from opsctl import ci, risk
from tests.fakes import RepoReads

PR = "https://github.com/me/app/pull/7"
RISKY = {
    "sign-in": ["src/lib/auth/session.ts", "src/app/login/page.tsx", "opsctl/claude_login.py", "src/signIn.ts",
                "src/app/sign-in/page.tsx", "lib/OAuthCallback.kt", "src/lib/permissions.ts", "src/middleware.ts", "src/lib/jwt.ts",
                "src/authz.ts", "src/lib/cookies.ts", "src/csrf.ts", "src/authenticate.ts", "src/lib/authenticator.py",
                "src/authorize.ts", "src/acl.ts", "src/roles.ts", "src/mfa.ts", "src/webauthn.ts"],
    "secrets": [".env.production", "src/lib/crypto/seal.ts", "opsctl/credential.py", "deploy/server.pem", ".gitleaks.toml",
                "src/lib/tokens.ts", "src/app/api/picker-token/route.ts", "src/apiKeys.ts", "credentials.txt"],
    "data": ["migrations/0044_x.ts", "db/seed.SQL", "src/lib/db/schema.ts", "src/deleteAccount.ts", "src/routes/destroy-account.ts", "opsctl/ref_delete.py",
             "deploy/systemd/hub-backup.service", "prisma/schema.prisma"],
    "money": ["src/billing/plan.ts", "src/app/api/stripe/route.ts", "src/lib/invoices.ts", "app/checkout.tsx"],
    "CI": [".github/workflows/greenlight.yml", ".github/CODEOWNERS", "scripts/verify.sh"],
}
HARMLESS = ["README.md", "docs/auth.md", "docs/screenshots/login-desktop.png", "src/components/calendar/Day.tsx",
            "design/tokens.css", "requirements.txt", "design/tokens.json", "src/styles/tokens.ts", "src/app/globals.css", "agents/ui-tokens.md",
            "src/lib/author.ts", "src/components/Keyboard.tsx", "scripts/build.sh"]


class ReasonTest(unittest.TestCase):
    def test_each_risky_kind_of_path_is_named_with_its_file(self):
        for kind, paths in RISKY.items():
            for p in paths:
                with self.subTest(path=p):
                    why = risk.reason({}, ["README.md", p])
                    self.assertIn(kind, why or "")
                    self.assertIn(p, why)

    def test_docs_ui_and_design_tokens_are_harmless(self):
        for p in HARMLESS:
            with self.subTest(path=p):
                self.assertIsNone(risk.reason({}, [p]))
        self.assertIsNone(risk.reason({}, []))

    def test_a_migration_counts_whatever_its_file_type(self):
        self.assertIn("data", risk.reason({}, ["migrations/notes.md"]))

    def test_a_critical_job_is_risky_without_any_path(self):
        self.assertIn("critical", risk.reason({"mode": "critical"}, []))
        self.assertIsNone(risk.reason({"mode": "light"}, []))

    def test_a_handoff_line_makes_the_job_risky_and_gives_its_why(self):
        for line in ("Risky: yes (sends mail)", "- **Risky:** yes (sends mail)", "   Risky: Yes (sends mail)"):
            with self.subTest(line=line):
                self.assertIn("sends mail", risk.reason({"handoff": "## Steps\n%s\n" % line}, []))
        for line in ("Risky: no", "Risky: no, yes it is safe", "a line `Risky: yes (x)` in a sentence",
                     "```\nRisky: yes (an example)\n```"):
            with self.subTest(line=line):
                self.assertIsNone(risk.reason({"handoff": line}, []))

    def test_a_long_handoff_of_blank_lines_is_scanned_fast(self):
        t = time.perf_counter()
        self.assertIsNone(risk.reason({"handoff": "\n" * 50000}, []))
        self.assertLess(time.perf_counter() - t, 1)

    def test_an_unreadable_file_list_is_risky(self):
        self.assertEqual(risk.reason({}, None), risk.UNREAD)


class FilesTest(unittest.TestCase):
    def setUp(self):
        self.repo = RepoReads()
        self.reads = ci.Reads(self.repo)

    def files(self, head="a" * 40):
        return self.reads.files(PR, head)

    def test_the_whole_list_is_read_once_per_head(self):
        seen = []
        reads = ci.Reads(lambda argv: seen.append(argv) or self.repo(argv))
        self.repo.files = ["a.py", "b.py"]
        for _ in range(3):
            self.assertEqual(reads.files(PR, "a" * 40), ["a.py", "b.py"])
        self.assertEqual(len(seen), 1)
        self.assertIn("--paginate", seen[0])
        self.assertEqual(ci.argv_repo(seen[0]), "me/app")
        self.repo.files = ["c.py"]
        self.assertEqual(reads.files(PR, "b" * 40), ["c.py"])

    def test_the_old_name_of_a_moved_file_counts(self):
        reads = ci.Reads(lambda argv: (0, json.dumps(["src/x.ts", "src/auth/x.ts"]) + "\n"))
        self.assertEqual(reads.files(PR, "a" * 40), ["src/x.ts", "src/auth/x.ts"])

    def reads_in(self, secs, head="a" * 40):
        """How often the list was fetched when it is asked for once a minute for secs, as the listener does."""
        cache, was = {}, len(self.repo.reads)
        for now in range(0, secs, 60):
            self.assertIsNone(ci.Reads(self.repo, cache, now).files(PR, head))
        return cache, len(self.repo.reads) - was

    def test_a_failed_read_is_none_and_read_again_after_a_wait_that_grows_to_ten_minutes(self):
        self.repo.files = False
        cache, n = self.reads_in(86400)
        self.assertGreater(n, 100)
        self.assertLessEqual(n, 148)
        self.repo.files = ["a.py"]
        self.assertEqual(ci.Reads(self.repo, cache, 86400).files(PR, "b" * 40), ["a.py"], "a new head is read at once")
        self.assertEqual(ci.Reads(self.repo, cache, 86400 + 600).files(PR, "a" * 40), ["a.py"])

    def test_a_list_cut_off_by_github_is_read_once_per_head(self):
        self.repo.files = ["f%d.py" % i for i in range(3000)]
        cache, n = self.reads_in(86400)
        self.assertEqual(n, 1)
        self.repo.files = ["a.py"]
        self.assertEqual(ci.Reads(self.repo, cache, 86400).files(PR, "b" * 40), ["a.py"])

    def test_nonsense_and_a_list_cut_off_by_github_are_not_a_list(self):
        for said in ("<html>", "{}", '"x"', json.dumps(["a.py", None]) + "\n" + "[1]"):
            with self.subTest(said=said):
                self.assertIsNone(ci.Reads(lambda argv: (0, said)).files(PR, "a" * 40))
        self.repo.files = ["f%d.py" % i for i in range(3000)]
        self.assertIsNone(self.files())


if __name__ == "__main__":
    unittest.main()
