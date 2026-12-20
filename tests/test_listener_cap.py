import unittest

from opsctl import state
from tests.test_listener import Case


class SaveCapTest(Case):
    def project_capped(self):
        self.L._save(self.w.now)
        return state.load(self.sd)["listener"]["project_capped"]

    def test_save_records_project_cap(self):
        self.L.cap = {"blocked": True}
        self.assertTrue(self.project_capped())

    def test_save_records_no_cap(self):
        self.assertFalse(self.project_capped())
        self.L.cap = {"blocked": False}
        self.L._save(self.w.now + 100)
        self.assertFalse(state.load(self.sd)["listener"]["project_capped"])


if __name__ == "__main__":
    unittest.main()
