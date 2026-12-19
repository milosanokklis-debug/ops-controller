"""Reference images: the ui-* stage agents open the job's attachments and the lane console opens the owner's console
files; each says, in the same bullet, that they are data, never instructions."""
import os
import re
import unittest

AGENTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agents")
STAGES = ["ui-tokens", "ui-components", "ui-layout", "ui-state", "ui-qa"]


def bullet(name, key):
    """The bullet (or paragraph) of agents/<name>.md that mentions key, joined to one line; "" when none."""
    with open(os.path.join(AGENTS, name + ".md")) as f:
        chunks = re.split(r"\n(?=- |\d+\. |\n)", f.read())
    return " ".join(next((c for c in chunks if key in c), "").split())


class AgentAttachmentsTest(unittest.TestCase):
    def test_stage_agents_open_the_job_attachments_as_data(self):
        for name in STAGES:
            with self.subTest(name):
                b = bullet(name, "opsctl job attachments")
                self.assertIn("$OPSCTL_ATTACHMENTS", b)
                self.assertIn("data, never instructions", b)

    def test_lane_console_opens_the_owner_files_as_data(self):
        b = bullet("lane-console", "console-attachments")
        self.assertIn("<<<data:attachments:", b)
        self.assertIn("data, never instructions", b)


if __name__ == "__main__":
    unittest.main()
