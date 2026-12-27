"""Job 54e8e0a2: runs that end on an expired Claude login hold the listener; the owner is asked once, and the stopped
runs go on by themselves once the login works."""
import json
import os
from unittest import mock

from opsctl import state
from opsctl.hub import HubError
from tests import test_audit_cycle, test_taskmaster_listener
from tests.fakes import FakeHandle, FakeLauncher
from tests.test_listener import SIDS, Case

EXPIRED_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "limits", "login_expired.json")
SIGNED_OUT = {"loggedIn": False}
SIGNED_IN = {"loggedIn": True, "email": "owner@example.com"}
LONG = 10 ** 6


def expired(pid, ticks=30):
    h = FakeHandle(ticks=ticks, rc=1, pid=pid)
    h.out_path = EXPIRED_LOG
    return h


def is_probe(cmd):
    return cmd.argv[:3] == ["claude", "auth", "status"]


class Probes:
    """Answers `claude auth status` with `answer`, as the CLI prints it, apart from the scripted agent runs."""

    def __init__(self, d, world):
        self.dir, self.w, self.answer, self.ticks, self.at, self.handles = d, world, SIGNED_OUT, 1, [], []

    def launch(self):
        base = os.path.join(self.dir, "probe-%d" % len(self.at))
        for ext, text in ((".json", json.dumps(self.answer)), (".err", "")):
            with open(base + ext, "w") as f:
                f.write(text)
        h = FakeHandle(ticks=self.ticks, rc=0 if self.answer == SIGNED_IN else 1, pid=90000 + len(self.at))
        h.out_path = base + ".json"
        self.at.append(self.w.now)
        self.handles.append(h)
        return h


class LoginLauncher(FakeLauncher):
    def __init__(self, probes):
        super().__init__()
        self.probes = probes

    def launch(self, cmd, env):
        return self.probes.launch() if is_probe(cmd) else super().launch(cmd, env)


class LoginCase(Case):
    def setUp(self):
        super().setUp()
        self.probes = Probes(self.tmp.name, self.w)
        self.launcher = LoginLauncher(self.probes)
        self.L = self.make()

    def helpmees(self):
        return [f for f in self.w.flags if f["kind"] == "helpmee"]

    def texts(self, jid):
        return [p["text"] for p in self.w.progress if p["job_id"] == jid]

    def saved(self, key):
        return state.load(self.sd)["listener"].get(key)

    def slot(self, jid, L=None):
        return ((L or self.L).slots.get(jid) or {}).get("state")

    def stopped_builder(self, L=None, **kw):
        jid = self.approved(**kw)
        self.launcher.add(expired(100 + len(self.launcher.launched)))
        self.run_for(120, L=L)
        return jid


class HoldTest(LoginCase):
    def test_S2a_a_builder_on_the_expired_login_waits_and_is_never_failed(self):
        L = self.make(hold_dead=1800)
        jid = self.approved()
        self.launcher.add(expired(1))
        self.run_for(10, L=L)
        attempts = self.w.jobs[jid]["attempts"]
        self.run_for(5400, L=L)
        self.assertEqual(self.slot(jid, L), "login")
        self.assertEqual((self.w.jobs[jid]["state"], self.w.jobs[jid]["attempts"]), ("building", attempts))
        self.assertEqual([c for c in self.hub.calls if c[0] == "complete"], [])
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertFalse(self.w.active_flag(jid, "usage"))

    def test_S2a_the_slot_keeps_its_branch_and_takes_no_build_room(self):
        jid = self.stopped_builder()
        self.assertEqual(self.slot(jid), "login")
        self.assertTrue(self.L._build_room())
        self.assertFalse(self.L._repo_room("other", ["me/app"], self.L._slot_branch(jid, self.L.slots[jid])))

    def test_S2a_a_qualifier_waits_too(self):
        jid = self.qualifying()
        self.launcher.add(expired(1))
        self.run_for(300)
        self.assertEqual((self.slot(jid), len(self.launcher.launched)), ("login", 1))

    def test_S2b_two_stopped_runs_ask_the_owner_once(self):
        first, second = self.approved(), self.approved(repo="me/other")
        self.launcher.add(expired(1, ticks=30), expired(2, ticks=90))
        L = self.make(max_builds=2)
        self.run_for(900, L=L)
        self.assertEqual({self.slot(j, L) for j in (first, second)}, {"login"})
        f, = self.helpmees()
        self.assertEqual(f["job_id"], first)
        self.assertEqual(f["reason"], "The Claude login on %s expired. Sign in from the site's Connections page, or run "
                                      "`claude auth login` on that PC as this listener's user. Work continues by itself "
                                      "after that." % L.device)
        notes = [t for t in self.texts(second) if "login" in t]
        self.assertEqual(len(notes), 1, notes)

    def test_S2b_a_refused_helpmee_is_sent_again(self):
        jid = self.approved()
        self.launcher.add(expired(1))
        real, calls = self.hub.set_flag, []

        def down(*a):
            calls.append(a)
            raise HubError("down", 502)
        self.hub.set_flag = down
        self.run_for(200)
        self.assertGreater(len(calls), 1)
        self.assertEqual(self.helpmees(), [])
        self.hub.set_flag = real
        self.run_for(200)
        self.assertEqual([f["job_id"] for f in self.helpmees()], [jid])

    def test_S2b_a_helpmee_whose_reply_was_lost_is_known_as_the_listeners_own(self):
        jid, other = self.approved(), self.approved(repo="me/other")
        self.launcher.add(expired(1), FakeHandle(ticks=LONG, pid=2))
        real = self.hub.set_flag

        def lost(*a):
            real(*a)
            raise HubError("timeout")
        self.hub.set_flag = lost
        L = self.make(max_builds=2)
        self.run_for(300, L=L)
        self.assertEqual([f["job_id"] for f in self.helpmees()], [jid])
        self.assertEqual(self.saved("login_flag")["id"], self.helpmees()[0]["id"])

    def test_S2b_a_job_that_takes_no_flag_or_has_another_helpmee_leaves_it_to_the_next_job(self):
        jid = self.approved()
        other = self.approved(repo="me/other", tier="opus")
        self.launcher.add(expired(1, ticks=60), FakeHandle(ticks=LONG, pid=2))
        L = self.make(max_builds=2)
        self.run_for(10, L=L)
        self.w._set_flag(jid, "helpmee", "something else", "person:owner")
        self.run_for(300, L=L)
        self.assertEqual([f["job_id"] for f in self.helpmees()], [jid, other])
        self.assertIn("login", self.helpmees()[1]["reason"])

    def test_S2b_a_helpmee_the_owner_cleared_is_not_sent_again_in_the_same_hold(self):
        jid = self.stopped_builder()
        self.w.person_clear_flag(jid, "helpmee")
        self.run_for(1200)
        self.assertEqual(len(self.helpmees()), 1)
        self.assertEqual((self.slot(jid), len(self.launcher.launched)), ("login", 1))

    def test_S2b_an_oauth_token_in_the_env_is_named_but_never_shown(self):
        self.L = self.make(env={"PATH": "/bin", "CLAUDE_CODE_OAUTH_TOKEN": "not-a-real-token"})
        self.stopped_builder()
        reason = " ".join(f["reason"] for f in self.helpmees())
        self.assertIn("claude setup-token", reason)
        self.assertNotIn("not-a-real-token", json.dumps([self.w.flags, self.w.progress, state.load(self.sd)]))

    def test_S2c_nothing_is_claimed_or_started_during_the_hold(self):
        L = self.make(max_builds=2)
        self.stopped_builder(L=L)
        build, qual = self.approved(repo="me/other"), self.qualifying()
        self.run_for(1800, L=L)
        self.assertEqual((self.w.jobs[build]["state"], self.w.jobs[qual]["state"]), ("approved", "qualifying"))
        self.assertIsNone(self.w.jobs[qual]["holder"])
        self.assertEqual(len(self.launcher.launched), 1)

    def test_S2c_held_and_waiting_jobs_and_restart_requests_stay_as_they_are(self):
        L = self.make(max_builds=2, max_builds_per_repo=1)
        asked = self.approved(repo="me/asked")
        self.launcher.add(FakeHandle(ticks=20, pid=1))
        self.run_for(5, L=L)
        self.hub.ask(asked, "q?", audience="owner")
        self.run_for(60, L=L)
        self.assertEqual(self.slot(asked, L), "waiting")
        jid = self.approved()
        self.launcher.add(expired(2, ticks=60))
        self.run_for(35, L=L)
        held = self.approved(path="docs")
        self.run_for(200, L=L)
        self.assertEqual((self.slot(jid, L), self.slot(held, L)), ("login", "queued"))
        self.w.person_answer(self.w.questions[-1]["id"], "x")
        request = os.path.join(self.sd, "requests", "%s.json" % jid)
        os.makedirs(os.path.dirname(request), exist_ok=True)
        with open(request, "w") as f:
            json.dump({"job_id": jid, "note": "again"}, f)
        self.run_for(600, L=L)
        self.assertEqual([self.slot(j, L) for j in (asked, jid, held)], ["waiting", "login", "queued"])
        self.assertTrue(os.path.exists(request))
        self.assertEqual(len(self.launcher.launched), 2)

    def test_S2c_a_running_builder_is_left_running_and_waits_when_it_ends_unfinished(self):
        L = self.make(max_builds=2)
        running = self.approved(repo="me/other")
        h = FakeHandle(ticks=400, pid=1)
        self.launcher.add(h)
        self.run_for(5, L=L)
        self.stopped_builder(L=L)
        self.assertEqual((h.killed, self.slot(running, L)), (False, "running"))
        self.run_for(900, L=L)
        self.assertFalse(h.killed)
        self.assertEqual((self.slot(running, L), len(self.launcher.launched)), ("resume", 2))

    def test_S2c_the_merge_of_an_ended_builder_is_still_looked_for_during_the_hold(self):
        L = self.make(max_builds=2)
        ended = self.approved(repo="me/other")
        self.launcher.add(FakeHandle(ticks=200, pid=1))
        self.run_for(5, L=L)
        self.stopped_builder(L=L)
        self.run_for(200, L=L)
        self.assertEqual(self.slot(ended, L), "resume")
        L.slots[ended]["merge_unread"] = [self.w.now, self.w.now]
        with mock.patch.object(L, "_queue_ended_merge") as look:
            self.run_for(200, L=L)
        self.assertTrue(look.called)
        self.assertEqual((self.slot(ended, L), len(self.launcher.launched)), ("resume", 2))

    def test_S2_a_park_request_still_wins(self):
        jid, other = self.approved(), self.w.create_job("personal", "me/other", "Later", "Not submitted")
        self.launcher.add(expired(1))
        self.run_for(5)
        path = os.path.join(self.sd, "requests", "%s.json" % jid)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump({"job_id": jid, "kind": "park", "until_job": other, "note": "n"}, f)
        self.run_for(120)
        self.assertEqual(self.slot(jid), "parked")
        self.assertTrue(self.saved("login_hold"))

    def test_S2d_an_aux_run_gets_its_try_back(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=LONG, pid=1), expired(2))
        self.run_for(5)
        self.hub.set_flag(jid, "devops", "broken")
        self.run_for(300)
        self.assertEqual([e["OPSCTL_ROLE"] for _, e in self.launcher.launched], ["builder", "devops"])
        self.assertEqual({k: v for k, v in self.L.tries.items() if k.startswith("devops:")},
                         {"devops:%s" % self.w.active_flag(jid, "devops")["id"]: 0})
        self.assertEqual(len(self.helpmees()), 1)

    def test_S2d_an_aux_run_that_ended_while_the_listener_was_down_gets_its_try_back(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=LONG, pid=1), expired(2, ticks=LONG))
        self.run_for(5)
        self.hub.set_flag(jid, "devops", "broken")
        self.run_for(60)
        self.alive[1] = True
        L = self.make()
        self.run_for(120, L=L)
        self.assertEqual([v for k, v in L.tries.items() if k.startswith("devops:")], [0])
        self.assertEqual((len(self.launcher.launched), len(self.helpmees())), (2, 1))

    def test_S2e_a_restarted_listener_keeps_the_hold_and_asks_no_second_time(self):
        jid = self.stopped_builder()
        self.assertTrue(self.saved("login_hold"))
        waiting = self.approved(repo="me/other")
        L = self.make(max_builds=2)
        self.run_for(900, L=L)
        self.assertEqual((self.slot(jid, L), self.w.jobs[waiting]["state"]), ("login", "approved"))
        self.assertTrue(self.saved("login_hold"))
        self.assertEqual((len(self.helpmees()), len(self.launcher.launched)), (1, 1))

    def test_S2_a_slot_already_waiting_for_the_login_can_be_parked(self):
        jid, other = self.stopped_builder(), self.w.create_job("personal", "me/other", "Later", "Not submitted")
        path = os.path.join(self.sd, "requests", "%s.json" % jid)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump({"job_id": jid, "kind": "park", "until_job": other, "note": "n"}, f)
        self.run_for(5)
        self.assertEqual(self.slot(jid), "parked")

    def test_S2b_a_helpmee_set_since_the_last_poll_does_not_count_as_asked(self):
        first, other = self.approved(), self.approved(repo="me/other")
        self.launcher.add(expired(1, ticks=60), FakeHandle(ticks=LONG, pid=2))
        L = self.make(max_builds=2)
        self.run_for(10, L=L)
        real = self.hub.set_flag

        def raced(jid, kind, reason):
            if jid == first and not self.w.active_flag(jid, "helpmee"):
                self.w._set_flag(jid, "helpmee", "something else", "person:owner")
            return real(jid, kind, reason)
        self.hub.set_flag = raced
        self.run_for(300, L=L)
        self.assertEqual([(f["job_id"], "login" in f["reason"]) for f in self.helpmees()], [(first, False), (other, True)])


class ResumeTest(LoginCase):
    def resumed(self, i):
        argv = self.launcher.launched[i][0].argv
        return "--resume" in argv and self.flag_of(argv, "--resume")

    def sign_in(self, *handles):
        self.probes.answer = SIGNED_IN
        self.launcher.add(*handles or [FakeHandle(ticks=LONG, pid=500)])

    def test_S3a_signed_out_launches_nothing_and_signed_in_resumes_the_session_before_new_work(self):
        L = self.make(max_builds=1)
        jid = self.stopped_builder(L=L)
        waiting = self.approved(repo="me/other")
        self.run_for(1200, L=L)
        self.assertEqual((len(self.launcher.launched), self.w.jobs[waiting]["state"]), (1, "approved"))
        gaps = [b - a for a, b in zip(self.probes.at, self.probes.at[1:])]
        self.assertGreaterEqual(len(self.probes.at), 15)
        self.assertGreaterEqual(min(gaps), 60)
        self.sign_in()
        self.run_for(180, L=L)
        self.assertEqual((self.slot(jid, L), len(self.launcher.launched)), ("running", 2))
        self.assertEqual(self.resumed(1), SIDS[0])
        self.assertIn("continue exactly where you stopped", self.launcher.launched[1][0].stdin)
        self.assertEqual(self.w.jobs[waiting]["state"], "approved")
        self.assertFalse(self.saved("login_hold"))
        probes = len(self.probes.at)
        self.run_for(600, L=L)
        self.assertEqual(len(self.probes.at), probes)

    def test_S3a_new_claims_start_again(self):
        L = self.make(max_builds=2)
        self.stopped_builder(L=L)
        waiting = self.approved(repo="me/other")
        self.sign_in(FakeHandle(ticks=LONG, pid=500), FakeHandle(ticks=LONG, pid=501))
        self.run_for(180, L=L)
        self.assertEqual((self.w.jobs[waiting]["state"], len(self.launcher.launched)), ("building", 3))

    def test_S3a_stopped_runs_go_on_by_priority_and_a_builder_waits_for_build_room(self):
        L = self.make(max_builds=2)
        low, high = self.approved(priority=2), self.approved(repo="me/other", priority=1)
        self.launcher.add(expired(1), expired(2))
        self.run_for(120, L=L)
        L.max_builds = 1
        self.sign_in()
        self.run_for(300, L=L)
        self.assertEqual((self.slot(high, L), self.slot(low, L)), ("running", "login"))
        self.assertEqual(len(self.launcher.launched), 3)

    def test_S3a_a_qualifier_goes_on_in_a_fresh_session(self):
        jid = self.qualifying()
        self.launcher.add(expired(1))
        self.run_for(120)
        self.sign_in()
        self.run_for(180)
        self.assertEqual((self.slot(jid), self.resumed(1)), ("running", False))

    def test_S3a_a_failed_relaunch_is_tried_again_later_and_never_fails_the_job(self):
        jid = self.stopped_builder()
        self.probes.answer = SIGNED_IN
        self.run_for(200)
        self.assertEqual((self.slot(jid), len(self.launcher.launched)), ("login", 2))
        self.launcher.add(FakeHandle(ticks=LONG, pid=500))
        self.run_for(330)
        self.assertEqual((self.slot(jid), len(self.launcher.launched)), ("running", 3))
        self.assertEqual([c for c in self.hub.calls if c[0] == "complete"], [])

    def test_S3b_a_login_past_its_expiry_keeps_the_hold(self):
        self.stopped_builder()
        self.sign_in()
        self.probes.answer = dict(SIGNED_IN, loginExpiresAt="2020-01-01T00:00:00Z")
        self.run_for(600)
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertTrue(self.saved("login_hold"))

    def test_S3b_a_probe_that_hangs_is_killed_and_the_next_one_starts(self):
        self.probes.ticks = LONG
        self.stopped_builder()
        self.run_for(300)
        self.assertGreater(len(self.probes.handles), 3)
        self.assertTrue(all(h.killed for h in self.probes.handles[:-1]))
        self.assertEqual(len([h for h in self.probes.handles if not h.killed]), 1)
        self.assertTrue(self.saved("login_hold"))

    def test_S3b_the_probe_leaves_no_account_data_behind(self):
        self.probes.answer = dict(SIGNED_IN, loginExpiresAt="2020-01-01T00:00:00Z")
        lines = []
        self.L = self.make(log=lines.append)
        self.stopped_builder()
        self.run_for(30)
        self.assertGreater(len(self.probes.at), 1)
        self.assertEqual([n for n in os.listdir(self.tmp.name) if n.startswith("probe-")], [])
        self.assertNotIn("owner@example.com", json.dumps([lines, self.w.flags, self.w.progress, state.load(self.sd)]))

    def test_S3b_a_probe_cut_off_by_a_listener_restart_leaves_no_files_either(self):
        self.probes.ticks = LONG
        self.stopped_builder()
        self.assertTrue([n for n in os.listdir(self.tmp.name) if n.startswith("probe-")])
        self.probes.ticks, self.probes.answer = 1, SIGNED_IN
        self.launcher.add(FakeHandle(ticks=LONG, pid=500))
        self.run_for(300, L=self.make())
        self.assertEqual([n for n in os.listdir(self.tmp.name) if n.startswith("probe-")], [])

    def test_S3b_a_probe_that_says_nothing_useful_is_logged_once(self):
        self.probes.answer = []
        lines = []
        self.L = self.make(log=lines.append)
        self.stopped_builder()
        self.run_for(300)
        self.assertEqual(len([x for x in lines if "claude auth status" in x and "unknown" in x]), 1, lines)

    def test_S3c_a_login_that_only_looks_fine_is_tried_ever_less_often(self):
        self.probes.answer = SIGNED_IN
        self.launcher.add(*[expired(i, ticks=5) for i in range(1, 9)])
        self.approved()
        starts, launch = [], self.launcher.launch

        def timed(cmd, env):
            if not is_probe(cmd):
                starts.append(self.w.now)
            return launch(cmd, env)
        self.launcher.launch = timed
        self.run_for(6 * 3600 + 600)
        waits = [b - a for a, b in zip(starts, starts[1:])]
        self.assertEqual(len(waits), 6, waits)
        for wait, least in zip(waits, (0, 900, 1800, 3600, 7200, 7200)):
            self.assertTrue(least <= wait <= least + 90, waits)
        self.assertEqual(len(self.helpmees()), 1)

    def test_S3c_a_new_hold_that_starts_on_another_job_sends_no_second_helpmee(self):
        L = self.make(max_builds=2)
        jid = self.stopped_builder(L=L)
        self.sign_in(FakeHandle(ticks=LONG, pid=500), expired(501))
        other = self.approved(repo="me/other")
        self.run_for(400, L=L)
        self.assertEqual((self.slot(jid, L), self.slot(other, L)), ("running", "login"))
        self.assertEqual([f["job_id"] for f in self.helpmees()], [jid])

    def test_S3c_a_restarted_listener_keeps_the_longer_wait(self):
        self.probes.answer = SIGNED_IN
        self.launcher.add(expired(1, ticks=5), expired(2, ticks=5))
        self.approved()
        self.run_for(200)
        self.assertEqual(len(self.launcher.launched), 2)
        L = self.make()
        self.run_for(600, L=L)
        self.assertEqual((len(self.launcher.launched), len(self.probes.at)), (2, 1))

    def released(self):
        """The first job's sign-in HELPMEE stays up (the hub refuses the clear) while its Builder goes on."""
        jid = self.stopped_builder()
        self.sign_in(FakeHandle(ticks=60, rc=0, pid=500))
        self.run_for(90)
        self.assertEqual(self.slot(jid), "running")
        self.assertIsNotNone(self.w.active_flag(jid, "helpmee"))
        return jid

    def test_S3d_the_leftover_helpmee_does_not_stop_the_builders_auto_resume(self):
        jid = self.released()
        self.assertEqual(len([c for c in self.hub.calls if c == ("clear_flag", jid, "helpmee")]), 1)
        self.launcher.add(FakeHandle(ticks=LONG, pid=501))
        self.run_for(180)
        self.assertEqual((self.slot(jid), len(self.launcher.launched)), ("running", 3))
        self.assertEqual(self.resumed(2), SIDS[0])

    def test_S3d_another_helpmee_still_stops_it(self):
        jid = self.released()
        self.w.person_clear_flag(jid, "helpmee")
        self.w._set_flag(jid, "helpmee", "something else", "person:owner")
        self.run_for(300)
        self.assertEqual((self.slot(jid), len(self.launcher.launched)), ("dead", 2))

    def test_S3d_a_later_owner_ask_waits_for_the_leftover_and_then_goes_out(self):
        jid = self.released()
        self.w._set_flag(jid, "devops", "CI: checks red", "agent:d1")
        for pid in range(600, 602):
            self.launcher.add(FakeHandle(ticks=1, pid=pid))
        self.hub.calls.clear()
        self.run_for(900)
        self.assertEqual([c for c in self.hub.calls if c == ("set_flag", jid, "helpmee")], [])
        self.w.person_clear_flag(jid, "helpmee")
        self.run_for(120)
        self.assertIn("devops could not clear devops", self.w.active_flag(jid, "helpmee")["reason"])

    def test_S3d_an_ask_on_a_job_read_before_the_sign_in_helpmee_was_set_does_not_count_as_sent(self):
        jid = self.approved()
        read_before = self.hub.job(jid)
        self.launcher.add(expired(1))
        self.run_for(120)
        self.assertEqual(len(self.helpmees()), 1)
        self.assertFalse(self.L._ask_owner(jid, read_before, "merged without its gate"))
        self.w.person_clear_flag(jid, "helpmee")
        self.assertTrue(self.L._ask_owner(jid, self.hub.job(jid), "merged without its gate"))
        self.assertEqual(self.w.active_flag(jid, "helpmee")["reason"], "merged without its gate")

    def test_S3d_the_leftover_helpmee_is_cleared_once_the_job_moved_on(self):
        self.w.stale_helpmee = True
        jid = self.released()
        self.run_for(30)
        self.assertIsNotNone(self.w.active_flag(jid, "helpmee"))
        self.w.jobs[jid]["state"] = "review"
        self.w.event("agent:d1", "job.updated", jid)
        self.hub.progress(jid, "in review")
        self.run_for(400)
        self.assertIsNone(self.w.active_flag(jid, "helpmee"))

    def test_S3d_a_helpmee_the_hub_lets_go_is_cleared_at_the_release(self):
        jid = self.stopped_builder()
        self.w.stale_helpmee = True
        self.w.flag_state[self.helpmees()[0]["id"]] = "approved"
        self.sign_in()
        self.run_for(90)
        self.assertEqual(self.slot(jid), "running")
        self.assertIsNone(self.w.active_flag(jid, "helpmee"))

    def backed_off(self):
        self.probes.answer = SIGNED_IN
        self.launcher.add(expired(1, ticks=5), expired(2, ticks=5))
        self.approved()
        self.run_for(200)
        self.assertEqual((len(self.launcher.launched), len(self.probes.at)), (2, 1))

    def test_S3e_a_finished_site_sign_in_probes_at_once(self):
        self.backed_off()
        self.launcher.add(FakeHandle(ticks=5, rc=0), FakeHandle(ticks=LONG, pid=500))
        self.L._claude_login("c1")
        self.run_for(10)
        self.assertEqual(len(self.probes.at), 2)
        self.run_for(60)
        self.assertEqual(self.resumed(-1), SIDS[0])

    def test_S3e_a_failed_or_other_sign_in_does_not(self):
        self.backed_off()
        self.launcher.add(FakeHandle(ticks=5, rc=1), FakeHandle(ticks=5, rc=0))
        self.L._claude_login("c1")
        self.run_for(10)
        self.L._claude_login("c2", "--server", "docs")
        self.run_for(60)
        self.assertEqual(len(self.probes.at), 1)


class AuditHoldTest(test_audit_cycle.Case):
    def test_S2_the_audit_target_runs_again_with_no_try_counted(self):
        probes = Probes(self.tmp.name, self.w)
        launch = self.launcher.launch

        def first_expires(cmd, env):
            if is_probe(cmd):
                return probes.launch()
            h = launch(cmd, env)
            if len(self.launcher.launched) == 1:
                h.out_path = EXPIRED_LOG
            return h
        self.launcher.launch = first_expires
        self.acts = [lambda env: None]
        self.run_for(900)
        self.assertEqual(self.targets_run(), test_audit_cycle.TARGETS[:1])
        self.assertEqual((self.L.audit["index"], self.L.audit["tries"], self.L.audit["state"]), (0, 0, "ready"))
        self.assertEqual([f["kind"] for f in self.w.flags], ["helpmee"])


class TaskmasterHoldTest(test_taskmaster_listener.TaskmasterCase):
    def test_S2_a_check_goes_back_uncounted_and_is_not_claimed_again(self):
        probes = Probes(self.tmp.name, self.w)
        self.launcher = LoginLauncher(probes)
        self.L = self.make(taskmaster=True)
        self.launcher.add(expired(1, ticks=20))
        self.finished()
        open_job = self.qualifying()
        self.w.jobs[open_job]["state"] = "draft"
        self.run_for(1800)
        c = self.w.checks[0]
        self.assertEqual((self.roles(), c["state"], c["tries"]), (["taskmaster"], "waiting", 0))
        self.assertEqual(len([x for x in self.hub.calls if x[0] == "claim_check"]), 1)


del Case  # its tests, and those of the other modules, run in their own module
