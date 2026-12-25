"""A Builder that asked for QA Kevin and died at a listener restart: its slot parks for QA Kevin and he starts."""
import os
import unittest

from opsctl import qa
from tests.fakes import FakeHandle
from tests.test_ci_watch import GREEN, HEAD, URL
from tests.test_qa_listener import RESULTS, KevinCase


class QaLostRestartTest(KevinCase):
    def restarted(self):
        """A second listener on the same state dir, as after a restart."""
        return self.make(systemctl=self.sc, device="me@pc", env={"PATH": "/bin", "OPSCTL_SETTINGS": self.settings})

    def request(self, jid):
        d = os.path.join(self.sd, "qa", jid)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "%s.md" % HEAD), "w") as f:
            f.write(RESULTS)
        self.hub.progress(jid, qa.request_entry(URL, HEAD))

    def review(self, jid):
        self.hub.report(jid, "PR open", state="review", pr_url=URL)
        self.gh.views[URL] = {"state": "OPEN", "headRefName": "ops/%s" % jid, "headRefOid": HEAD, "baseRefName": "main",
                              "isCrossRepository": False, "mergeable": "MERGEABLE", "statusCheckRollup": GREEN,
                              "isDraft": True}

    def test_adopted_builder_that_dies_with_a_qa_request_parks_for_kevin(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=900))
        self.alive[900] = True
        self.run_for(10)
        self.review(jid)
        self.request(jid)
        self.run_for(70)  # saved
        L2 = self.restarted()
        self.run_for(5, L=L2)
        self.assertEqual(L2.slots[jid]["state"], "running")
        self.alive[900] = False
        self.run_for(5, L=L2)
        s = L2.slots[jid]
        self.assertEqual(s["state"], "dead")
        self.assertIn("QA Kevin request for %s@%s pending" % (URL, HEAD[:12]), s["why"])
        ended = [m for m in self.logs if jid in m and "slot dead" in m]
        self.assertTrue(ended and "waiting for QA Kevin" in ended[-1], ended)
        self.assertNotIn("waiting for the watchdog and Devops", ended[-1])
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=960))
        self.run_for(120, L=L2)
        self.assertEqual(len(self.launched("qa-kevin")), 1)
        self.assertIn("%s:qa-kevin" % jid, L2.aux)

    def test_restart_with_the_slot_already_dead_and_a_stale_helpmee_starts_kevin(self):
        self.w.stale_helpmee = True
        jid = self.approved()
        self.w._set_flag(jid, "helpmee", "Job approved but its lease was lost", "device:d9")
        self.w.now += 1
        self.launcher.add(FakeHandle(ticks=20, rc=1, pid=900))
        self.run_for(10)
        self.review(jid)
        self.run_for(30)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        self.request(jid)  # then the listener restarts
        L2 = self.restarted()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=960))
        self.run_for(120, L=L2)
        self.assertEqual(L2.slots[jid]["state"], "dead")
        self.assertEqual(len(self.launched("qa-kevin")), 1)
        self.assertIsNone(self.w.active_flag(jid, "helpmee"))


if __name__ == "__main__":
    unittest.main()
