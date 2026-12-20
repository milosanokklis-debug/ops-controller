import json
import os
import unittest

from tests.test_listener import Case


class RestartDropTest(Case):
    def request(self, jid):
        os.makedirs(os.path.join(self.sd, "requests"), exist_ok=True)
        p = os.path.join(self.sd, "requests", "%s.json" % jid)
        with open(p, "w") as f:
            json.dump({"job_id": jid}, f)
        return p

    def drop_log(self, jid):
        logs = []
        self.L.log = logs.append
        p = self.request(jid)
        self.L._restarts(self.w.now)
        self.assertFalse(os.path.exists(p))
        return "\n".join(logs)

    def test_restart_of_approved_job_says_it_waits_for_a_claim(self):
        jid = self.approved()
        self.assertIn("approved and waits for a claim", self.drop_log(jid))

    def test_restart_of_unknown_job_keeps_the_old_reason(self):
        out = self.drop_log("00000000-0000-0000-0000-000000000000")
        self.assertIn("no job of this device", out)
        self.assertNotIn("waits for a claim", out)


if __name__ == "__main__":
    unittest.main()
