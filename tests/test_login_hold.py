"""Job 54e8e0a2: runs that end on an expired Claude login hold the listener; the owner is asked once, and the stopped
runs go on by themselves once the login works."""
import json
import os

from opsctl import state
from tests import test_audit_cycle, test_taskmaster_listener
from tests.fakes import FakeHandle, FakeLauncher
from tests.test_listener import Case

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
        h = FakeHandle(ticks=self.ticks, rc=0 if self.answer.get("loggedIn") else 1, pid=90000 + len(self.at))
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
            from opsctl.hub import HubError
            calls.append(a)
            raise HubError("down", 502)
        self.hub.set_flag = down
        self.run_for(200)
        self.assertGreater(len(calls), 1)
        self.assertEqual(self.helpmees(), [])
        self.hub.set_flag = real
        self.run_for(200)
        self.assertEqual([f["job_id"] for f in self.helpmees()], [jid])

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


del Case  # its tests, and those of the other modules, run in their own module
