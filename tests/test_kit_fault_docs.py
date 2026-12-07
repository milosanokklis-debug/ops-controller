"""The Devops docs say kit faults become hub-lane jobs through `opsctl job kit-fault`."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class KitFaultDocs(unittest.TestCase):
    def test_design_and_owner_steps_describe_the_kit_fault_step(self):
        for name in ("docs/design.md", "docs/owner-steps.md"):
            with open(os.path.join(ROOT, name)) as f:
                text = " ".join(f.read().split())
            self.assertIn("opsctl job kit-fault", text, name)
            self.assertIn("kit fault", text, name)
            self.assertIn("hub-lane job", text, name)
            self.assertIn("sighting", text, name)


if __name__ == "__main__":
    unittest.main()
