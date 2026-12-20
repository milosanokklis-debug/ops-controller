"""Kit fault listener-approved-job-lease-lost-unclaimed: an approved job on a repo with room waited for hours while a
build slot was free. Not a lease: an approved job holds none. The hub hands out the oldest approved job, so while one
repo was full with a backlog of older approved jobs, every claim returned another job for that repo, the listener held
it, its held queue reached max_builds and claims stopped. The listener now sends the repos it has no room on."""
import io
import os
import unittest

from opsctl import jobcli
from tests.fakes import FakeHandle
from tests.test_slots import LONG, SlotCase, builders


class StarvedClaimTest(SlotCase):
    def setUp(self):
        super().setUp()
        self.L = self.make(max_builds=2)
        self.a1 = self.approved(repo="me/app", path="a1")
        self.launcher.add(*[FakeHandle(ticks=LONG, pid=101 + i) for i in range(3)])
        self.run_for(5)

    def test_approved_job_on_a_repo_with_room_is_claimed_behind_a_full_repos_backlog(self):
        backlog = [self.approved(repo="me/app", path="a%d" % i) for i in (2, 3)]
        b = self.approved(repo="me/site")
        self.run_for(180)
        self.assertEqual(builders(self.L), sorted([self.a1, b]))
        self.assertEqual(builders(self.L, "queued"), sorted(backlog))
        self.assertIn(("claim", "approved", "exclude_repos", ("me/app",)), self.hub.calls)

    def test_no_claim_around_full_repos_while_every_listed_approved_job_is_on_one(self):
        self.L.max_builds = 3
        backlog = [self.approved(repo="me/app", path="a%d" % i) for i in (2, 3, 4)]
        self.run_for(35)
        self.approved(repo="me/app", path="a5")
        self.run_for(300)
        self.assertEqual(builders(self.L, "queued"), sorted(backlog))
        self.assertEqual([c for c in self.hub.calls if "exclude_repos" in c], [])

    def test_claims_around_full_repos_never_pile_up_branch_held_jobs(self):
        dead = self.approved(repo="me/site", path="d", branch="shared")
        self.L.max_builds = 3
        self.run_for(35)
        self.L.slots[dead].update(state="dead", dead_at=self.w.now)
        backlog = [self.approved(repo="me/app", path="a%d" % i) for i in (2, 3, 4)]
        site = [self.approved(repo="me/site", path="s%d" % i, branch="shared") for i in range(3)]
        self.run_for(300)
        self.assertEqual(builders(self.L), [self.a1])
        self.assertEqual(builders(self.L, "queued"), sorted(backlog + site[:1]))
        self.assertEqual([self.w.jobs[j]["state"] for j in site[1:]], ["approved", "approved"])

    def test_over_60_repos_to_skip_stops_the_claims_as_before(self):
        self.L.max_builds = 3
        held = [self.approved(repo="me/app", path="a%d" % i, related_repos=["me/aa%d_%02d" % (i, k) for k in range(21)])
                for i in (2, 3, 4)]
        self.run_for(35)
        extra = self.approved(repo="me/app", path="a5")
        self.run_for(300)
        self.assertEqual(builders(self.L, "queued"), sorted(held))
        self.assertEqual(self.w.jobs[extra]["state"], "approved")

    def test_a_hub_that_ignores_exclude_repos_stops_the_claims_as_before(self):
        logs = []
        self.L.log = logs.append
        claim = self.hub.claim_stage
        self.hub.claim_stage = lambda stage, exclude_projects=False, agent=None, exclude_repos=(): claim(
            stage, exclude_projects, agent)
        backlog = [self.approved(repo="me/app", path="a%d" % i) for i in (2, 3, 4)]
        b = self.approved(repo="me/site")
        self.run_for(300)
        self.assertEqual(builders(self.L), [self.a1])
        self.assertEqual(builders(self.L, "queued"), sorted(backlog))
        self.assertEqual(self.w.jobs[b]["state"], "approved")
        self.assertEqual(len([m for m in logs if "ignores the claim exclude_repos" in m]), 1)

    def test_held_queue_full_on_a_branch_with_no_full_repo_stops_the_claims_as_before(self):
        self.L = self.make(max_builds=2, max_builds_per_repo=3)
        self.w.jobs[self.a1].update(state="done")
        x = self.approved(repo="me/x", path="x1", branch="shared")
        self.run_for(35)
        held = [self.approved(repo="me/x", path="x%d" % i, branch="shared") for i in (2, 3, 4)]
        self.run_for(200)
        self.assertEqual(builders(self.L), [x])
        self.assertEqual(builders(self.L, "queued"), sorted(held[:2]))
        self.assertEqual(self.w.jobs[held[2]]["state"], "approved")

    def test_job_leased_live_by_another_device_is_never_claimed(self):
        other = self.w.device("d2", "personal")
        b = self.approved(repo="me/site")
        self.assertEqual(other.claim_stage("approved")["id"], b)
        self.run_for(120)
        self.assertEqual(builders(self.L), [self.a1])
        self.assertNotIn(b, self.L.slots)
        self.assertEqual(self.w.jobs[b]["holder"], "d2")

    def test_restart_of_an_approved_unleased_job_is_not_lease_lost_and_the_listener_claims_it(self):
        b = self.approved(repo="me/site")
        self.w.jobs[b].update(holder=None, lease_expires_at=None)
        out = io.StringIO()
        rc = jobcli.main(["restart", "--note", "stalled"], out=out, hub=self.hub,
                         env={"OPSCTL_STATE_DIR": self.sd, "OPSCTL_ROLE": "devops", "OPSCTL_JOB_ID": b,
                              "OPSCTL_SETTINGS": os.path.join(self.sd, "settings.json")})
        self.assertEqual(rc, 0, out.getvalue())
        self.assertNotIn("lease", out.getvalue())
        self.assertIn("approved", out.getvalue())
        self.assertFalse(os.path.exists(os.path.join(self.sd, "requests", "%s.json" % b)))
        self.run_for(120)
        self.assertEqual(builders(self.L), sorted([self.a1, b]))


if __name__ == "__main__":
    unittest.main()
