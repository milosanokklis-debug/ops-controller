"""The plugins step: a public design marketplace that cannot be added is a retry, not a missing access grant."""
import unittest

from tests.test_setup import Case


class PublicMarketplaceTest(Case):
    def test_AC_1_6_a_public_marketplace_that_fails_is_not_an_access_step(self):
        b = self.box()
        b.sign_in("alice@example.com")
        b.fake("marketplace_add_fails", "Nutlope/hallmark")
        p = b.run("--lane", "personal")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        line = [x for x in p.stdout.splitlines() if x.startswith("[plugins] next:")]
        self.assertEqual(len(line), 1, p.stdout)
        self.assertIn("Nutlope/hallmark", line[0])
        self.assertNotIn("read access", line[0])


if __name__ == "__main__":
    unittest.main()
