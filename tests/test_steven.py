"""Step 6: answers resume waiting agents; Steven on question flags; must-ask questions become HELPMEE with no
model; Devops on stalled and devops flags; restart requests."""
import json
import os
import unittest

from tests.agentsim import ScriptLauncher
from tests.fakes import FakeHandle, FakeLauncher
from tests.test_listener import SIDS, Case

try:
    from opsctl import rules
except ImportError:  # red: the module does not exist yet
    rules = None


def agent_of(cmd):
    return cmd.argv[cmd.argv.index("--agent") + 1]


MENTION = ("May the live check move to after the merge? The route needs the Access service token, which I may not "
           "read, so I cannot run it before merging.")


class Step6(Case):
    def setUp(self):
        super().setUp()
        self.assertIsNotNone(rules, "opsctl.rules is missing")

    def builder_waiting(self, question="stdlib json or a new dep?", extra=()):
        """An approved job whose builder asks a steven question and exits."""
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=20, rc=0, pid=401), *extra)
        self.run_for(10)
        self.hub.ask(jid, question)
        self.run_for(30)
        self.assertEqual(self.L.slots[jid]["state"], "waiting")
        return jid


class StevenTest(Step6):
    def test_AC_6_1_steven_then_builder_resumes(self):
        jid = self.builder_waiting(extra=(FakeHandle(ticks=10 ** 6, pid=402), FakeHandle(ticks=10 ** 6, pid=403)))
        self.run_for(60)
        names = [agent_of(c) for c, _ in self.launcher.launched]
        self.assertEqual(names, ["ops-builder", "bigbosssteven"])
        st = self.launcher.launched[1]
        self.assertEqual(st[1]["OPSCTL_ROLE"], "steven")
        self.assertIn("stdlib json or a new dep?", st[0].stdin)
        self.run_for(120)  # steven still has not answered: no second steven while it runs, no resume
        q = self.w.open_questions(jid)[0]
        self.hub.answer(q["id"], "stdlib json")  # what steven's opsctl job answer does
        self.run_for(120)
        names = [agent_of(c) for c, _ in self.launcher.launched]
        self.assertEqual(names, ["ops-builder", "bigbosssteven", "ops-builder"])
        b = self.launcher.launched[2][0]
        self.assertEqual(b.argv[b.argv.index("--resume") + 1], SIDS[0])
        self.assertIn("stdlib json", b.stdin)
        self.assertEqual(self.L.slots[jid]["state"], "running")

    def test_AC_6_1_no_resume_while_a_question_is_open(self):
        jid = self.builder_waiting(extra=(FakeHandle(ticks=10 ** 6, pid=404),))
        self.run_for(600)
        self.assertEqual([agent_of(c) for c, _ in self.launcher.launched], ["ops-builder", "bigbosssteven"])
        self.assertEqual(self.L.slots[jid]["state"], "waiting")

    def test_AC_6_1_no_builder_resume_near_the_limit(self):
        jid = self.builder_waiting(extra=(FakeHandle(ticks=10 ** 6, pid=405),))
        self.usage.near = True
        self.hub.answer(self.w.open_questions(jid)[0]["id"], "stdlib")
        self.run_for(300)
        self.assertEqual([agent_of(c) for c, _ in self.launcher.launched], ["ops-builder", "bigbosssteven"])


class HelpmeeTest(Step6):
    def test_AC_6_2_rules(self):
        for text in ("Should I buy the $20/month Pro plan?", "Can I publish the package to npm?",
                     "Email the users about the change?", "Should I read the API key from secrets.env?",
                     "Delete the production database table?", "Can we change the goal of the job to X?",
                     "Should I upgrade to the paid tier?"):
            self.assertTrue(rules.needs_owner(text), text)
        for text in ("Use stdlib json or add a dependency?", "Which test runner does the repo use?",
                     "Rename the helper to parse_args?"):
            self.assertIsNone(rules.needs_owner(text), text)

    def test_a_mention_alone_is_not_owner_only(self):
        for text in (MENTION, "Does the billing page test need a stored fixture?",
                     "Should the parser count tokens per line or per word?",
                     "The poller publishes an event; should the test wait for it?",
                     "The card shows $5 a month; round it or keep cents?", "Which file holds the credentials loader?",
                     "The route needs the token; mock it in the test?", "Should I rename the design tokens file?",
                     "Should the poller subscribe to the events?", "Does it subscribe to the job queue?",
                     "Should the worker subscribe to user.created events?"):
            with self.subTest(text=text):
                self.assertIsNone(rules.needs_owner(text))

    def test_a_request_is_owner_only(self):
        secret, money, publish = "secrets or accounts", "spending money", "publishing or messaging anyone"
        data, goal = "deleting data", "changing what the job is for"
        for text, why in (
                ("Should I read the API key from secrets.env?", secret), ("Use the token from the vault?", secret),
                ("Can you give me the Access service token?", secret),
                ("I need a new API token, can you create one?", secret), ("Please paste the password here", secret),
                ("The token expired, can you rotate it?", secret), ("The token expired. Can you rotate it?", secret),
                ("A new private key is needed", secret), ("The password needs to be reset", secret),
                ("Can I open `conf/prod/secrets.env`?", secret), ("We need the deploy credentials", secret),
                ("I need you to sort out the token", secret), ("Can I create a Stripe account?", secret),
                ("Delete the old accounts?", secret), ("Can I sign up for a Vercel account?", secret),
                ("Should I pay for the $20/month API plan?", money), ("Can I use the $20/month plan?", money),
                ("May I add a credit card for billing?", money), ("Should I start the paid subscription?", money),
                ("Buying a domain ok?", money), ("Can I subscribe to the Pro plan?", money),
                ("Should I set up billing?", money), ("A subscription is required, ok?", money),
                ("Can I publish the package to npm?", publish), ("Should I be tweeting it?", publish),
                ("Email the users about the change?", publish), ("Can I make the repo public?", publish),
                ("Should the notes be published now?", publish), ("We announced it early, fine?", publish),
                ("Should I write a press release?", publish),
                ("Can you regenerate the token?", secret), ("Please update the password.", secret),
                ("What's the API key?", secret), ("Can I have the token?", secret),
                ("Please upload the private key.", secret), ("Need API key.", secret), ("I\u2019ll need the token.", secret),
                ("Waiting on the API key from you.", secret), ("Log in with my password?", secret),
                ("Can I access the credentials?", secret), ("The token expired.\nCan you rotate it?", secret),
                ("The token expired, can you regenerate it?", secret),
                ("Can you create, e.g. in the dashboard, a token?", secret),
                ("Should I enable billing?", money), ("Can I renew the subscription?", money),
                ("This costs $30 a month, ok?", money), ("Can I order the certificate for $99?", money),
                ("Can you get the post published?", publish), ("Is it ok if this gets published?", publish),
                ("Can you put out a press release?", publish), ("Should the package be publicly published?", publish),
                ("Can you refresh the token?", secret), ("The API key is missing, can you add it?", secret),
                ("Can I look at the secrets file?", secret), ("Please supply the API key.", secret),
                ("The deploy requires a token. Could you provide it?", secret), ("Can I invalidate the API key?", secret),
                ("Drop the token?", secret), ("Should I make a payment?", money),
                ("Is a payment of 20 dollars ok?", money), ("Is $20 ok for a domain?", money),
                ("Can the token be rotated?", secret),
                ("Should the token be revoked?", secret),
                ("Should the old API key be deleted?", secret),
                ("May the password be reset?", secret),
                ("Should a new token be created?", secret),
                ("Can the credentials be shared with the reviewer?", secret),
                ("Can the token be read from the vault?", secret),
                ("Can the account be deleted?", secret),
                ("The token has to be replaced.", secret),
                ("Could you tell me the password?", secret),
                ("Can I write the token into the config?", secret),
                ("Can I commit the token?", secret),
                ("Can I load/source secrets.env?", secret),
                ("Can I grab the token from the env file?", secret),
                ("Should the credit card be charged?", money),
                ("Can the subscription be renewed?", money),
                ("Should billing be enabled?", money),
                ("Can I switch to the $20 plan?", money),
                ("Is a $50 budget approved?", money),
                ("Should the token have been rotated?", secret), ("Can tokens get revoked?", secret),
                ("Can I subscribe to Vercel?", money), ("Should I subscribe to the service?", money),
                ("Can I subscribe to Vercel to get webhooks?", money), ("Should I subscribe us to Vercel?", money),
                ("Can I subscribe to Confluent for Kafka topics?", money),
                ("Can I upgrade to the $20 plan?", money),
                ("Can I upgrade to the $20/month plan?", money),
                ("Can we upgrade to the $20/month tier?", money),
                ("Upgrade to $20/month?", money),
                ("Should I upgrade Vercel to the $20 plan?", money),
                ("Can I upgrade the subscription?", money),
                ("Can I subscribe for $20 a month?", money),
                ("Can we go with the $20 plan?", money),
                ("Can I extend the subscription?", money),
                ("The token is old. Should I delete it?", secret),
                ("The API key expired, can you generate it?", secret),
                ("The password is in the vault, can I copy it?", secret),
                ("May I retrieve the token?", secret),
                ("Can I extract the token from the vault?", secret),
                ("Can I view the credentials?", secret),
                ("Is it fine to have it published to npm?", publish),
                ("Delete the production database table?", data), ("Can we change the goal of the job to X?", goal)):
            with self.subTest(text=text):
                self.assertEqual(rules.needs_owner(text), why)

    def test_AC_6_2_spend_money_question_becomes_helpmee_without_a_model(self):
        jid = self.builder_waiting(question="Should I pay for the $20/month API plan?")
        self.run_for(120)
        self.assertEqual([agent_of(c) for c, _ in self.launcher.launched], ["ops-builder"])
        owner = [q for q in self.w.questions if q["job_id"] == jid and q["audience"] == "owner"]
        self.assertEqual(len(owner), 1)
        self.assertIn("$20/month", owner[0]["text"])
        self.assertTrue(self.w.active_flag(jid, "helpmee"))
        steven_q = [q for q in self.w.questions if q["job_id"] == jid and q["audience"] == "steven"][0]
        self.assertIn("escalated to the owner", steven_q["answer"].lower())
        self.assertIsNone(self.w.active_flag(jid, "question"))
        self.assertEqual(self.L.slots[jid]["state"], "waiting")

    def test_a_mention_only_question_goes_to_steven(self):
        jid = self.builder_waiting(question=MENTION, extra=(FakeHandle(ticks=10 ** 6, pid=408),))
        self.run_for(120)
        self.assertEqual([agent_of(c) for c, _ in self.launcher.launched], ["ops-builder", "bigbosssteven"])
        self.assertEqual([q for q in self.w.questions if q["audience"] == "owner"], [])
        self.assertIsNone(self.w.active_flag(jid, "helpmee"))

    def test_a_not_achieved_question_with_owner_words_in_its_steps_goes_to_steven(self):
        text = ("NOT ACHIEVED: we need the API key of the service\n"
                "step 2: not run (Delete the old records and publish the page)")
        self.assertIsNotNone(rules.needs_owner(text))
        jid = self.builder_waiting(question=text, extra=(FakeHandle(ticks=10 ** 6, pid=408),))
        self.run_for(120)
        self.assertEqual([agent_of(c) for c, _ in self.launcher.launched], ["ops-builder", "bigbosssteven"])
        self.assertEqual([q for q in self.w.questions if q["audience"] == "owner"], [])
        self.assertIsNone(self.w.active_flag(jid, "helpmee"))

    def test_AC_6_3_steven_twice_then_helpmee(self):
        jid = self.builder_waiting(extra=(FakeHandle(ticks=5, rc=0, pid=406), FakeHandle(ticks=5, rc=0, pid=407)))
        self.run_for(600)
        names = [agent_of(c) for c, _ in self.launcher.launched]
        self.assertEqual(names, ["ops-builder", "bigbosssteven", "bigbosssteven"])
        self.assertTrue(self.w.active_flag(jid, "helpmee"))
        self.assertEqual(len([q for q in self.w.questions if q["audience"] == "owner"]), 1)


class OwnerOnlyPromptTest(unittest.TestCase):
    """The prompts hold every owner-only rule that rules.py may miss."""
    WORDS = ("money", "publish", "messag", "secret", "creat", "rotat", "past", "deleting a secret", "account",
             "reading an account", "deleting data", "goal")
    LISTS = (("bigbosssteven.md", "## HELPMEE: when the owner must decide", "\n## "),
             ("project-manager.md", "- `question:<id>`", "\n- `"))

    def test_the_owner_only_lists_name_every_rule(self):
        root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agents")
        for name, start, end in self.LISTS:
            with open(os.path.join(root, name), encoding="utf-8") as f:
                section = f.read().split(start)[1].split(end)[0].lower()
            for word in self.WORDS:
                with self.subTest(agent=name, word=word):
                    self.assertIn(word, section)


class DevopsTest(Step6):
    def test_AC_6_4_devops_on_stalled(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=501), FakeHandle(ticks=10 ** 6, pid=502))
        self.run_for(10)
        self.hub.set_flag(jid, "stalled", "slot dead for 5 min")
        self.run_for(300)
        names = [agent_of(c) for c, _ in self.launcher.launched]
        self.assertEqual(names, ["ops-builder", "devops"])
        d = self.launcher.launched[1]
        self.assertEqual(d[1]["OPSCTL_ROLE"], "devops")
        self.assertIn("slot dead for 5 min", d[0].stdin)
        self.assertIn("stalled", d[0].stdin)

    def test_AC_6_4_devops_on_devops_flag_twice_then_helpmee(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=503), FakeHandle(ticks=5, rc=0, pid=504),
                          FakeHandle(ticks=5, rc=0, pid=505))
        self.run_for(10)
        self.hub.set_flag(jid, "devops", "gh auth fails")
        self.run_for(900)
        self.assertEqual([agent_of(c) for c, _ in self.launcher.launched], ["ops-builder", "devops", "devops"])
        f = self.w.active_flag(jid, "helpmee")
        self.assertTrue(f)
        self.assertIn("devops could not clear devops", f["reason"])


class RestartTest(Step6):
    def request(self, jid, note="builder died"):
        d = os.path.join(self.sd, "requests")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "%s.json" % jid), "w") as f:
            json.dump({"job_id": jid, "note": note}, f)
        return os.path.join(d, "%s.json" % jid)

    def test_AC_6_5_restart_resumes_dead_builder(self):
        jid = self.approved()
        self.w._set_flag(jid, "helpmee", "stuck", "owner")  # a flagged Builder is not auto-resumed: its slot goes dead
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=601), FakeHandle(ticks=10 ** 6, pid=602))
        self.run_for(60)
        self.assertEqual(self.L.slots[jid]["state"], "dead")
        rq = self.request(jid)
        self.run_for(60)
        b = self.launcher.launched[1][0]
        self.assertEqual(b.argv[b.argv.index("--resume") + 1], SIDS[0])
        self.assertIn("builder died", b.stdin)
        self.assertFalse(os.path.exists(rq))
        self.assertEqual(self.L.slots[jid]["state"], "running")

    def test_AC_6_5_restart_without_session_starts_fresh_with_the_log(self):
        jid = self.approved()
        self.w._set_flag(jid, "helpmee", "stuck", "owner")  # a flagged Builder is not auto-resumed: its slot goes dead
        self.launcher.add(FakeHandle(ticks=5, rc=0, pid=603), FakeHandle(ticks=10 ** 6, pid=604))
        L = self.make(session_exists=lambda cwd, sid: False)
        self.run_for(60, L=L)
        self.hub.progress(jid, "step 2 of 4 done", step=2, of=4, branch="ops/%s" % jid)
        self.request(jid)
        self.run_for(60, L=L)
        b = self.launcher.launched[1][0]
        self.assertNotIn("--resume", b.argv)
        self.assertIn("--session-id", b.argv)
        self.assertIn("step 2 of 4 done", b.stdin)

    def test_AC_6_5_restart_for_unheld_job_dropped(self):
        jid = self.approved()
        rq = self.request("j999")
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=605))
        self.run_for(60)
        self.assertFalse(os.path.exists(rq))
        self.assertEqual(len(self.launcher.launched), 1)
        self.assertIn(jid, self.L.slots)

    def test_AC_6_5_restart_kills_a_hung_agent(self):
        jid = self.approved()
        hung = FakeHandle(ticks=10 ** 6, pid=606)
        self.launcher.add(hung, FakeHandle(ticks=10 ** 6, pid=607))
        self.run_for(30)
        self.request(jid, "log idle 40 min")
        self.run_for(30)
        self.assertTrue(hung.killed)
        self.assertEqual(len(self.launcher.launched), 2)


if __name__ == "__main__":
    unittest.main()


class ReviewFixTest(Step6):
    """Review fixes for step 6."""

    def test_AC_6_2_rules_catch_word_forms(self):
        for text in ("Am I paying for the API?", "Is deleting the users table ok?", "I deleted the prod db, fine?",
                     "Can I change the job's goal?", "Changing the goal to Y?", "Sending an email to customers?",
                     "Should I be tweeting it?", "Use the token from the vault?", "Buying a domain ok?"):
            self.assertTrue(rules.needs_owner(text), text)

    def test_AC_6_2_escalation_is_not_repeated_when_the_answer_fails(self):
        jid = self.builder_waiting(question="Should I pay for the $20/month API plan?")
        real = self.hub.answer
        fails = [1, 1]

        def flaky(qid, text):
            if fails:
                fails.pop()
                from opsctl.hub import HubError
                raise HubError("503", 503)
            return real(qid, text)
        self.hub.answer = flaky
        self.run_for(300)
        owner = [q for q in self.w.questions if q["job_id"] == jid and q["audience"] == "owner"]
        self.assertEqual(len(owner), 1)
        steven_q = [q for q in self.w.questions if q["job_id"] == jid and q["audience"] == "steven"][0]
        self.assertIn("escalated to the owner", (steven_q["answer"] or "").lower())

    def test_AC_6_3_escalated_answer_after_two_tries(self):
        jid = self.builder_waiting(extra=(FakeHandle(ticks=5, rc=0, pid=410), FakeHandle(ticks=5, rc=0, pid=411)))
        self.run_for(600)
        steven_q = [q for q in self.w.questions if q["job_id"] == jid and q["audience"] == "steven"][0]
        self.assertIn("escalated to the owner", (steven_q["answer"] or "").lower())

    def test_AC_6_4_failed_devops_launches_count(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=10 ** 6, pid=510))
        self.run_for(10)
        self.hub.set_flag(jid, "devops", "gh auth fails")
        calls = []

        def prep(job, role):
            if role == "devops":
                calls.append(1)
                raise RuntimeError("gh not logged in")
            return self.prepare(job, role)
        self.L.prepare = prep
        self.run_for(900)
        self.assertEqual(len(calls), 2)
        self.assertTrue(self.w.active_flag(jid, "helpmee"))

    def test_AC_6_1_hung_steven_is_killed_and_counted(self):
        jid = self.builder_waiting(extra=(FakeHandle(ticks=10 ** 7, pid=412), FakeHandle(ticks=10 ** 7, pid=413)))
        hung = None
        self.run_for(60)
        hung = [h for h in [self.L.aux_handles.get("%s:steven" % jid)] if h][0]
        self.run_for(2 * 3600 + 120)
        self.assertTrue(hung.killed)
        self.assertTrue(self.w.active_flag(jid, "helpmee"))

    def test_AC_6_4_steven_only_where_the_builder_slot_is(self):
        jid = self.builder_waiting(extra=(FakeHandle(ticks=10 ** 6, pid=414),))
        other = FakeLauncher()
        L2 = self.make(launcher=other, state_dir=self.sd + "-2", hub=self.w.device("d2", "personal"))
        for t in range(int(self.w.now), int(self.w.now) + 120):
            self.w.tick(t)
            L2.tick(t)
        self.assertEqual(other.launched, [])

    def test_AC_6_5_restart_waits_for_open_questions(self):
        jid = self.builder_waiting(extra=(FakeHandle(ticks=10 ** 6, pid=415),))
        d = os.path.join(self.sd, "requests")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "%s.json" % jid), "w") as f:
            json.dump({"job_id": jid, "note": "x"}, f)
        self.run_for(120)
        self.assertEqual([agent_of(c) for c, _ in self.launcher.launched], ["ops-builder", "bigbosssteven"])


class FreshJobTest(Step6):
    """Job b51dc48b (2026-11-28): the Builder asked BigBossSteven and exited; the full `GET /jobs` read in _fresh came
    back without the job (the ops-hub client before 0.4.1 cut its stdout at 64 KiB: a JSON parse failure, so a string),
    the slot was dropped as "job gone", and Steven never ran (on_poll starts Steven only where the Builder's slot is).
    _fresh now reads the one job (GET /jobs/:id); a jobs() reply that is not a list is "unknown", never "gone"."""

    def listing(self, reply):
        full = self.hub.jobs
        self.hub.jobs = lambda flag=None, state=None, open_only=False, progress_since=None: (
            full(flag, state, open_only, progress_since) if open_only else reply)

    def asks_and_exits(self, reply):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=20, rc=0, pid=401), FakeHandle(ticks=10 ** 6, pid=402))
        self.run_for(10)
        self.hub.ask(jid, "stdlib json or a new dep?")
        self.listing(reply)
        self.run_for(60)
        return jid

    def check_steven_runs(self, jid):
        self.assertIn(jid, self.L.slots)
        self.assertEqual(self.L.slots[jid]["state"], "waiting")
        names = [agent_of(c) for c, _ in self.launcher.launched]
        self.assertEqual(names, ["ops-builder", "bigbosssteven"])

    def test_b51dc48b_list_cut_to_a_string(self):
        self.check_steven_runs(self.asks_and_exits('[{"id": "j1", "title": "cut at 64 Ki'))

    def test_b51dc48b_list_without_the_job(self):
        self.check_steven_runs(self.asks_and_exits([]))

    def test_404_drops_the_slot(self):
        jid = self.approved()
        self.launcher.add(FakeHandle(ticks=20, rc=0, pid=401))
        self.run_for(10)
        self.hub.job = lambda job_id: None
        self.run_for(30)
        self.assertNotIn(jid, self.L.slots)

    def test_hub_error_is_unknown(self):
        from opsctl.hub import HubError

        def boom(*a, **k):
            raise HubError("GET /jobs/x: 503", 503)
        self.hub.job = self.hub.jobs = boom
        self.assertIs(self.L._fresh("x"), False)


class StevenCiRoutingTest(unittest.TestCase):
    """BigBossSteven hands CI/CD problems to devops through the Builder (Steven has no flag command), never HELPMEE."""

    def setUp(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agents",
                               "bigbosssteven.md")) as f:
            self.t = f.read()

    def test_ci_cd_section_before_helpmee_routes_to_devops(self):
        self.assertIn("## CI/CD problems", self.t)
        self.assertLess(self.t.index("## CI/CD problems"), self.t.index("## HELPMEE"))
        ci = self.t.split("## CI/CD problems")[1].split("\n## ")[0]
        for want in ("failed check", "merge conflict", "workflow", "devops handles it",
                     'opsctl job flag set --kind devops --reason "'):
            self.assertIn(want, ci)

    def test_helpmee_list_excludes_ci_cd(self):
        helpmee = self.t.split("## HELPMEE")[1].split("\n## ")[0]
        self.assertIn("Never a HELPMEE for a CI/CD problem", " ".join(helpmee.split()))

    def test_2cc83fc1_steven_reads_pr_before_merge_answer(self):
        ci = self.t.split("## CI/CD problems")[1].split("\n## ")[0]
        for want in ("gh pr view <url> --json statusCheckRollup,mergeStateStatus", "gh pr list --head ops/<job id>",
                     "Wait for checks", "no --admin"):
            self.assertIn(want, ci)
        helpmee = self.t.split("## HELPMEE")[1].split("\n## ")[0]
        self.assertIn("never for a blocked merge, pending or red CI, or an `--admin` question", " ".join(helpmee.split()))

    def test_3fe638d5_infra_overrun_order(self):
        infra = " ".join(self.t.split("## Infra overrun")[1].split("\n## ")[0].split())
        steps = ("Check the numbers against the diff", "opsctl job infra-approve-from-task --quote",
                 "answer with a cheaper way", "opsctl job infra-helpmee --reason")
        places = [infra.index(step) for step in steps]
        self.assertEqual(places, sorted(places))
        self.assertIn("Nothing approves Grafana over the free plan", infra)

    def test_steven_itself_cannot_set_flags(self):
        from opsctl.jobcli import ROLE_CMDS
        self.assertFalse([c for c in ROLE_CMDS["steven"] if c.startswith("flag")])
