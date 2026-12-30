"""Job aa34a934: on a board with a project manager (PM) every way to the owner goes through the PM (docs/hub/pm.md,
"Ways to the owner")."""
import ast
import glob
import json
import os
import re
import tempfile
import unittest
from unittest import mock

from opsctl import browser_gate, browser_session, imagegen, jobcli, newrepo, owner_path, state, watchdog
from opsctl.hub import HubError
from tests import test_art_direction, test_board_pm, test_jobcli, test_owner_action, test_updater
from tests.memhub3 import marked

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = os.path.join(ROOT, "docs", "hub", "pm.md")
HEADING = "## Ways to the owner"
OWNER_CALLS = {"add_owner_todo", "ask_branch_repair", "propose_project", "propose_efficiency", "_ask_owner", "_pm_helpmee",
               "raise_question", "raise_to_owner"}


def _constant(node):
    return node.value if isinstance(node, ast.Constant) else None


def _reaches_owner(call):
    """The call asks the owner, sets a HELPMEE, or may do so: an audience or a flag kind that is not written out counts."""
    name = getattr(call.func, "attr", getattr(call.func, "id", None))
    if name in OWNER_CALLS:
        return True
    if name in ("ask", "_post_question"):
        said = [k.value for k in call.keywords if k.arg == "audience"]
        return bool(said) and _constant(said[0]) != "steven"
    if name == "set_flag":
        kind = _constant(call.args[1]) if len(call.args) > 1 else None
        return kind in (None, "helpmee")
    return False


def ways():
    """{(file, function)} of every call in opsctl/ that can reach the owner; the hub client itself only carries them.
    The lane console posts to the flag route itself, without the hub client's set_flag."""
    found = set()
    for path in glob.glob(os.path.join(ROOT, "opsctl", "**", "*.py"), recursive=True):
        name = os.path.relpath(path, ROOT)
        if name == "opsctl/hub.py":
            continue
        with open(path) as f:
            tree = ast.parse(f.read())
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and any(
                    isinstance(n, ast.Call) and _reaches_owner(n) or _constant(n) == "/flags" for n in ast.walk(fn)):
                found.add((name, fn.name))
    return found


def table():
    """The rows of the doc's table: [way, where, with a PM, without one]."""
    with open(DOC) as f:
        text = f.read()
    if HEADING not in text:
        return []
    lines = text.split(HEADING, 1)[1].split("\n## ")[0].splitlines()
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in lines if line.startswith("|")]
    return rows[2:]


class TheList(unittest.TestCase):
    def test_every_call_that_reaches_the_owner_is_in_the_table(self):
        listed = {(path, fn) for _, where, *_ in table()
                  for path, fns in re.findall(r"`(opsctl/[\w/]+\.py)`((?:,? `\w+`)+)", where) for fn in re.findall(r"`(\w+)`", fns)}
        self.assertEqual(sorted(ways() - listed), [], "new ways to the owner: add them to docs/hub/pm.md, 'Ways to the owner'")
        self.assertEqual(sorted(listed - ways()), [], "the table names code that no longer reaches the owner")

    def test_every_row_says_what_happens_with_and_without_a_pm(self):
        rows = table()
        self.assertTrue(rows, "docs/hub/pm.md has no table under %r" % HEADING)
        for row in rows:
            self.assertEqual(len(row), 4, row)
            self.assertTrue(all(row), row)

    def test_the_hubs_own_ways_are_listed(self):
        text = "\n".join(" | ".join(r) for r in table())
        for way in ("auto-retry", "branch repair", "sign-in", "Approval", "proposal", "Job dead", "PC offline", "summary"):
            self.assertIn(way.lower(), text.lower())


class Kept(unittest.TestCase):
    """The PM's command settles an item while the listener reads the folder."""

    def test_an_item_settled_meanwhile_is_no_error(self):
        with tempfile.TemporaryDirectory() as d:
            for text in ("one", "two"):
                owner_path.keep(d, {"id": "j"}, "helpmee", text)
            gone = next(iter(owner_path.items(d)))
            names = os.listdir(os.path.join(d, owner_path.ITEMS))
            owner_path.drop(d, gone)
            with mock.patch.object(owner_path.os, "listdir", return_value=names):
                self.assertEqual(len(owner_path.items(d)), 1)
            owner_path.drop(d, gone)


class Texts(unittest.TestCase):
    """What the agents and the docs say about the way to the owner."""
    TO_OWNER = re.compile(r"owner-step|job helpmee|infra-helpmee|kind helpmee|owner-action")
    CLASSIC = {"agents/project-manager.md"}  # runs on classic projects only, which have no PM

    def read(self, path):
        with open(os.path.join(ROOT, path), encoding="utf-8") as f:
            return " ".join(f.read().split())

    def test_an_agent_that_can_ask_the_owner_knows_the_pm_raises_it(self):
        files = [os.path.relpath(p, ROOT) for d in ("agents", "agents/shared", "docs/hub")
                 for p in glob.glob(os.path.join(ROOT, d, "*.md"))]
        told = [p for p in files if p not in self.CLASSIC | {"docs/hub/opsctl.md"} and self.TO_OWNER.search(self.read(p))]
        for path in ("agents/bigbosssteven.md", "agents/devops.md", "agents/taskmaster.md", "docs/hub/builder.md"):
            self.assertIn(path, told)
        for path in told:
            with self.subTest(path=path):
                self.assertIn("PM raises", self.read(path))

    def test_no_text_promises_the_owners_own_answer_to_what_the_pm_gets(self):
        self.assertNotIn("Wait for the owner's answer", self.read("agents/bigbosssteven.md"))
        self.assertIn("the PM or the owner was asked", self.read("docs/hub/devops.md"))
        self.assertIn("the PM raises it to the owner", self.read("docs/hub/guide.md"))

    def test_the_roles_send_the_owners_matters_through_the_pm(self):
        with open(os.path.join(ROOT, "opsctl", "roles.json"), encoding="utf-8") as f:
            roles = json.load(f)
        self.assertIn("the PM raises to the owner", roles["builder"]["task"])
        self.assertIn("`opsctl pm escalate`", roles["pm"]["task"])

    def test_the_pm_doc_says_where_the_rule_holds_and_what_it_leaves_open(self):
        text = self.read("docs/hub/pm.md").split("## Where the rule holds")[-1].split(" ## ")[0]
        for want in ("`opsctl/owner_path.py`", "the listener", "v3.122", "calls the hub API itself with the device's key",
                     "classic projects", "workspaces", "`standing_board_pm`", "v3.109", "Before Start project"):
            with self.subTest(want=want):
                self.assertIn(want, text)


def setup_of(case):
    """The test case without its own tests."""
    return type(case.__name__, (case,), {n: None for n in dir(case) if n.startswith("test_")})


class ProjectBoard:
    """The job is a change job of an active AI-managed project."""

    def put_on_board(self, w, jid, sd):
        self.pid = w.create_project("personal", "Big", ["me/app"], state="active")
        w.projects[self.pid].update(mode="managed", drive="auto", lane=w.jobs[jid]["lane"])
        w.jobs[jid].update(project_id=self.pid, project_role="change", drive="auto")


class StandingBoard:
    """The job is on a standing board, and this device's listener has seen the hub's board routes."""

    def put_on_board(self, w, jid, sd):
        w.jobs[jid].update(board_id="general-x", drive="auto")
        state.save(sd, {"listener": {"pm_routes": True}})


class Commands:
    """One test per command that calls the owner on a board without a PM."""

    def setUp(self):
        super().setUp()
        self.put_on_board(self.w, self.jid, self.state_dir())

    def state_dir(self):
        return self.sd

    def to_pm(self):
        """[(kind, text)] of what waits for the PM: marked questions, and what this device keeps for its listener."""
        asked = [(marked(q)[1], q["text"].split("\n", 1)[1]) for q in self.w.open_questions(self.jid) if marked(q)]
        return asked + [(i["kind"], i["text"]) for i in owner_path.items(self.state_dir()).values()]

    def handed(self, rc_out, kind, text, rc=0):
        """The PM has the one item with the original text, the owner nothing, and the agent was told."""
        self.assertEqual(rc_out[0], rc, rc_out)
        self.assertIn("project manager", rc_out[1])
        self.assertNotIn("the owner is asked", rc_out[1])
        items = self.to_pm()
        self.assertEqual([k for k, _ in items], [kind], items)
        self.assertIn(text, items[0][1])
        self.nothing_for_the_owner()

    def nothing_for_the_owner(self):
        self.assertEqual([q["text"] for q in self.w.open_questions(self.jid, "owner")], [])
        self.assertIsNone(self.w.active_flag(self.jid, "helpmee"))
        self.assertEqual(self.w.owner_todos, [])


class JobCommands(Commands):
    def test_helpmee_of_steven(self):
        self.building()
        self.handed(self.run_("steven", "helpmee", "--text", "HELPMEE: no Stripe login on this PC"), "helpmee",
                    "HELPMEE: no Stripe login on this PC")

    def test_helpmee_flag_of_devops(self):
        self.building()
        self.handed(self.run_("devops", "flag", "set", "--kind", "helpmee", "--reason", "the disk needs a new cable"), "helpmee",
                    "the disk needs a new cable")

    def test_a_connection_that_needs_the_owners_sign_in(self):
        self.building()
        self.handed(self.run_("devops", "flag", "set", "--kind", "helpmee", "--reason", "connection lane-x: sign in on the site"),
                    "connection", "connection lane-x: sign in on the site")

    def test_a_job_that_takes_no_question_keeps_the_item_on_this_device(self):
        self.w.jobs[self.jid]["state"] = "awaiting_approval"
        self.handed(self.run_("devops", "flag", "set", "--kind", "helpmee", "--reason", "the disk is full"), "helpmee",
                    "the disk is full")

    def test_imagegen_asks_once(self):
        self.building()
        with mock.patch.object(imagegen, "mcp_list", lambda env=None: (0, "")):
            self.handed(self.run_("builder", "imagegen"), "imagegen", "HELPMEE (image generator", rc=3)
            self.handed(self.run_("builder", "imagegen"), "imagegen", "HELPMEE (image generator", rc=3)

    def test_owner_step(self):
        self.building()
        steps = os.path.join(self.sd, "steps.md")
        with open(steps, "w") as f:
            f.write("1. Plug the printer in")
        self.handed(self.run_("builder", "owner-step", "--title", "Plug in the printer", "--steps-file", steps, "--blocks",
                              "the print test"), "owner-step", "Plug in the printer")
        item, = owner_path.items(self.sd).values()
        self.assertEqual({k: item["args"][k] for k in ("title", "steps", "blocks", "fingerprint")},
                         {"title": "Plug in the printer", "steps": "1. Plug the printer in", "blocks": "the print test",
                          "fingerprint": "plug-in-the-printer"})

    def test_a_qualifiers_question(self):
        self.qualifying()
        self.handed(self.run_("qualifier", "ask", "--text", "Which of the two shops?"), "question", "Which of the two shops?")
        self.assertEqual(self.w.jobs[self.jid]["state"], "needs_answers")

    def test_a_new_repo(self):
        self.qualifying()
        with open(os.path.join(self.sd, "settings.json"), "w") as f:
            f.write('{"github": {"default": "me"}}')
        ask = ("qualifier", "new-repo", "ask", "--name", "me/launcher", "--why", "the app's code")
        with mock.patch.object(newrepo, "check_free", lambda gh, full: None):
            self.handed(self.run_(*ask), "new-repo", newrepo.question("me/launcher", "the app's code"))
            self.assertIn("is already open", self.run_(*ask)[1])
            self.assertEqual(len(self.to_pm()), 1)

    def test_browser_sign_in_and_confirm(self):
        self.building()
        env = {"OPSCTL_JOB_ID": self.jid, "OPSCTL_STATE_DIR": self.sd, "OPSCTL_ROLE": "devops",
               "OPSCTL_SETTINGS": os.path.join(self.sd, "settings.json")}
        holder = browser_session.Holder.__new__(browser_session.Holder)
        holder.hub, holder.jid, holder.env = self.hub, self.jid, env
        for kind, text in (("sign-in", browser_gate.SIGN_IN + ": a sign-in page"), ("confirm", browser_gate.CONFIRM + ": may Devops?")):
            for _ in range(2):  # the second time it is open already
                with self.assertRaises(browser_session.Asked) as e:
                    holder._ask(text)
                self.handed((0, str(e.exception)), kind, text)
            waits = browser_gate.waiting(self.hub.job(self.jid))
            self.assertTrue(waits and waits["open"])
            for q in self.w.open_questions(self.jid):
                q["answer"] = "x"

    def test_what_the_owner_has_already_is_not_handed_over_again(self):
        self.building()
        env = {"OPSCTL_JOB_ID": self.jid, "OPSCTL_STATE_DIR": self.sd, "OPSCTL_ROLE": "devops",
               "OPSCTL_SETTINGS": os.path.join(self.sd, "settings.json")}
        holder = browser_session.Holder.__new__(browser_session.Holder)
        holder.hub, holder.jid, holder.env = self.hub, self.jid, env

        def browser(text=browser_gate.SIGN_IN + ": a sign-in page"):
            with self.assertRaises(browser_session.Asked):
                holder._ask(text)

        def image():
            with mock.patch.object(imagegen, "mcp_list", lambda env=None: (0, "")):
                self.assertEqual(self.run_("builder", "imagegen")[0], 3)
        for ask, again in ((image, image), (browser, browser), (browser, lambda: browser(browser_gate.SIGN_IN + ": another page"))):
            with self.subTest(ask=ask):
                ask()
                (q,) = self.w.open_questions(self.jid)
                self.hub.raise_question(q["id"], "please sign in")
                again()
                self.assertEqual([x["id"] for x in self.w.open_questions(self.jid)], [q["id"]])
                self.assertEqual(owner_path.items(self.sd), {})
                q = next(x for x in self.w.questions if x["id"] == q["id"])
                q["answer"] = "done"
                self.w._clear_flag(self.jid, "helpmee", "person:owner")

    def test_what_the_owner_has_as_a_helpmee_is_not_handed_over_again(self):
        self.w.jobs[self.jid]["state"] = "awaiting_approval"
        ask = ("devops", "flag", "set", "--kind", "helpmee", "--reason", "the disk is full")
        self.run_(*ask)
        ((name, item),) = owner_path.items(self.sd).items()
        owner_path.raise_to_owner(self.hub, item, "buy a disk")
        owner_path.drop(self.sd, name)
        self.run_(*ask)
        self.assertEqual(self.to_pm(), [])

    def test_a_long_item_or_a_note_with_a_blank_line_is_not_handed_over_again(self):
        self.w.jobs[self.jid]["state"] = "awaiting_approval"
        env = {"OPSCTL_STATE_DIR": self.sd, "OPSCTL_SETTINGS": os.path.join(self.sd, "settings.json")}
        for kind in ("helpmee", "connection"):
            for text, note in (("the disk is full", "buy a disk\nWhy: one\n\ntwo\n \nTried: x"), ("connection a: " + "x " * 1200, "buy it")):
                with self.subTest(kind=kind, text=text[:20]):
                    self.assertTrue(owner_path.raise_to_owner(self.hub, {"job": self.jid, "kind": kind, "text": text}, note))
                    flag = self.w.active_flag(self.jid, "helpmee")
                    flag["reason"] = flag["reason"][:owner_path.REASON_MAX]  # the hub's cap
                    self.assertTrue(owner_path.hand_over(self.hub, self.hub.job(self.jid), kind, text, env))
                    self.assertEqual((owner_path.items(self.sd), self.w.open_questions(self.jid)), ({}, []))
                    self.w._clear_flag(self.jid, "helpmee", "person:owner")

    def test_another_item_whose_words_are_in_a_raised_helpmee_reaches_the_pm(self):
        self.w.jobs[self.jid]["state"] = "awaiting_approval"
        for kind, text in (("helpmee", "server A has its disk full and needs a new one"),
                           ("connection", "connection lane-x: the disk full")):
            owner_path.raise_to_owner(self.hub, {"job": self.jid, "kind": kind, "text": text}, "Pay for the bigger server: disk full")
            for other in ("disk full", text[:20], "Pay for the bigger server: disk full"):
                with self.subTest(kind=kind, other=other):
                    self.run_("devops", "flag", "set", "--kind", "helpmee", "--reason", other)
                    ((name, item),) = owner_path.items(self.sd).items()
                    self.assertEqual(item["text"], other)
                    owner_path.drop(self.sd, name)
            self.run_("devops", "flag", "set", "--kind", "helpmee", "--reason", text)
            self.assertEqual(owner_path.items(self.sd), {})
            self.w._clear_flag(self.jid, "helpmee", "person:owner")

    def test_steven_answers_nothing_that_waits_for_the_pm(self):
        self.building()
        for kind in owner_path.OWNER_ONLY + ("imagegen", "helpmee", "question"):
            self.hub.ask(self.jid, owner_path.mark(kind, "text"))
            rc, out = self.run_("steven", "answer", "--question", self.w.questions[-1]["id"], "--text", "yes")
            self.assertEqual(rc, 2, out)
            self.assertIsNone(self.w.questions[-1]["answer"])

    def test_an_unreadable_project_or_state_stops_the_command_and_tells_nobody(self):
        self.building()
        self.w.jobs[self.jid].update(project_id="p-x", project_role="change")
        self.hub.project_mode = mock.Mock(side_effect=HubError("503", 503))
        rc, out = self.run_("steven", "helpmee", "--text", "HELPMEE: a login")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.to_pm(), [])
        self.nothing_for_the_owner()


class ProjectJobCommands(ProjectBoard, JobCommands, test_jobcli.Case):
    pass


class StandingJobCommands(StandingBoard, JobCommands, test_jobcli.Case):
    pass


class DirectionCommands(Commands):
    def test_the_question_and_failed_images(self):
        self.as_builder()
        self.handed(self.direction(*self.options()), "direction", test_art_direction.PREFIX + "Which look?")
        self.assertIn("open already", self.direction(*self.options())[1])
        self.assertEqual(len(self.to_pm()), 1)

    def test_failed_images(self):
        self.as_builder()
        failed = ("builder", "direction", "--round", "1", "--failed", "no login")
        self.handed(self.run_(*failed), "direction", test_art_direction.FAILED % "no login", rc=3)
        self.assertIn("open already", self.run_(*failed)[1])
        self.assertEqual(len(self.to_pm()), 1)


class ProjectDirection(ProjectBoard, DirectionCommands, setup_of(test_art_direction.DirectionTest)):
    pass


class StandingDirection(StandingBoard, DirectionCommands, setup_of(test_art_direction.DirectionTest)):
    pass


class OwnerActions(Commands):
    def setUp(self):
        super().setUp()
        self.w.jobs[self.jid].update(holder="d1", lease_expires_at=self.w.now + 10 ** 6)

    def state_dir(self):
        return self.env["OPSCTL_STATE_DIR"]

    def nothing_for_the_owner(self):
        super().nothing_for_the_owner()
        self.hub.ask_branch_repair.assert_not_called()

    def test_branch_repair(self):
        self.handed(self.repair(), "branch-repair", "A test file was committed")
        (item,) = owner_path.items(self.state_dir()).values()
        self.assertEqual({k: item["args"][k] for k in ("repo", "target", "why")},
                         {"repo": "me/app", "target": self.one, "why": "A test file was committed"})
        self.assertTrue(item["args"]["commits"], "the owner's button needs what goes")

    def test_a_repair_that_cannot_be_is_refused_before_the_pm_hears_it(self):
        self.assertEqual(self.repair(to="main")[0], 2)
        self.assertEqual(self.to_pm(), [])

    def test_credential(self):
        self.handed(self.credential(), "connection", "connection %s: Job files cannot be read." % test_owner_action.attachments.ROW)


class ProjectOwnerActions(ProjectBoard, OwnerActions, test_owner_action.Case):
    pass


class StandingOwnerActions(StandingBoard, OwnerActions, test_owner_action.Case):
    pass


class NoPm(test_jobcli.Case):
    """The boards that keep today's path: the owner hears it from the command itself."""

    def helpmee(self):
        self.building()
        rc, out = self.run_("steven", "helpmee", "--text", "HELPMEE: a login")
        self.assertEqual((rc, out), (0, "HELPMEE raised\n"))
        return self.w.active_flag(self.jid, "helpmee")["reason"]

    def standing(self, **conf):
        self.w.jobs[self.jid].update(board_id="general-x", drive="auto")
        state.save(self.sd, {"listener": {"pm_routes": conf.get("routes", True)}})
        with open(os.path.join(self.sd, "settings.json"), "w") as f:
            f.write('{"standing_board_pm": %s}' % conf.get("on", "true"))

    def test_no_board(self):
        self.assertEqual(self.helpmee(), "HELPMEE: a login")

    def test_a_classic_project_and_a_workspace(self):
        pid = self.w.create_project("personal", "Old", ["me/app"], state="active")
        self.w.projects[pid]["mode"] = "classic"
        self.w.jobs[self.jid].update(project_id=pid, project_role="change", drive="auto")
        self.assertEqual(self.helpmee(), "HELPMEE: a login")

    def test_standing_board_pm_off(self):
        self.standing(on="false")
        self.assertEqual(self.helpmee(), "HELPMEE: a login")

    def test_a_hub_before_the_board_routes(self):
        self.standing(routes=False)
        self.assertEqual(self.helpmee(), "HELPMEE: a login")

    def test_the_plan_job_and_a_plan_drive_qualifier_ask_the_owner(self):
        for role in ("plan", "change"):
            with self.subTest(role):
                self.jid = self.w.create_job("personal", "me/app", "T", "p")
                ProjectBoard.put_on_board(self, self.w, self.jid, self.sd)
                self.w.jobs[self.jid].update(project_role=role, drive="plan")
                self.qualifying()
                self.assertEqual(self.run_("qualifier", "ask", "--text", "Which goal?")[0], 0)
                self.assertEqual([q["text"] for q in self.w.open_questions(self.jid, "owner")], ["Which goal?"])

    def test_a_hub_that_does_not_know_the_mark_asks_the_owner_for_a_qualifier(self):
        self.standing()
        self.w.owner_path = False
        self.qualifying()
        self.assertEqual(self.run_("qualifier", "ask", "--text", "Which shop?")[0], 0)
        self.assertEqual([q["text"] for q in self.w.open_questions(self.jid, "owner")], ["Which shop?"])


class InfraCommands(Commands):
    def test_infra_helpmee_asks_the_owner_with_the_table(self):
        self.handed(self.run_("steven", "infra-helpmee", "--reason", "the queue needs a paid worker"), "infra",
                    "HELPMEE (infra overrun): the queue needs a paid worker")


class ProjectInfra(ProjectBoard, InfraCommands, setup_of(test_jobcli.InfraStevenTest)):
    pass


class StandingInfra(StandingBoard, InfraCommands, setup_of(test_jobcli.InfraStevenTest)):
    pass


class ListenerWays:
    """What the listener itself had for the owner. self.jid builds on a board with a PM; its PM runs end one by one."""

    def setUp(self):
        super().setUp()
        self.jid = self.building()

    def nothing_for_the_owner(self):
        self.assertEqual([q["text"] for q in self.w.open_questions(self.jid, "owner")], [])
        self.assertEqual([f["reason"] for f in self.helpmees()], [])
        self.assertEqual(self.w.owner_todos, [])

    def items(self):
        return owner_path.items(self.sd)

    def keep(self, kind="helpmee", text="the staging host is gone", args=None):
        owner_path.keep(self.sd, self.w.jobs[self.jid], kind, text, args)
        (name,) = self.items()
        return name

    def one_event(self, text):
        self.assertEqual(self.kinds_of_pms().count("owner"), 1, (self.kinds_of_pms(), self.logs))
        self.assertIn(text, self.prompts("owner")[0])
        self.nothing_for_the_owner()

    def left_by_the_pm(self, n=2):
        for _ in range(n):
            self.run_for(120)
            self.end("pm")
        self.run_for(120)

    def test_a_question_only_the_owner_decides_goes_to_the_pm_and_not_to_steven(self):
        self.hub.ask(self.jid, "please pay for the API plan with the credit card")
        self.run_for(300)
        self.one_event("credit card")
        self.assertNotIn("steven", self.roles())
        (q,) = self.w.open_questions(self.jid)
        self.assertEqual(marked(q)[1], "helpmee")
        first = self.w.questions[0]["answer"]
        self.assertTrue(first.startswith(jobcli.ESCALATED_HEAD), first)
        self.assertIn("project manager", first)
        self.assertEqual(self.roles().count("builder"), 1, "it waits for the answer")

    def test_a_question_steven_could_not_answer_returns_to_the_pm_once_and_then_the_system_raises_it(self):
        self.hub.ask(self.jid, "which port does the API use?")
        self.run_for(60)
        self.end("pm")
        for _ in range(2):
            self.run_for(120)
            self.end("steven")
        self.run_for(120)
        self.one_event("which port")
        self.assertEqual(self.roles(), ["builder", "pm", "steven", "steven", "pm"])
        self.end("pm")
        self.left_by_the_pm(1)
        self.run_for(1200)
        self.assertEqual(self.roles(), ["builder", "pm", "steven", "steven", "pm", "pm"], "no loop")
        (q,) = self.w.open_questions(self.jid)
        self.assertEqual(q["audience"], "owner")
        self.assertIn("which port", q["text"])
        (f,) = self.helpmees()
        self.assertTrue(f["reason"].startswith("PM limit: project manager: "), f)

    def test_not_achieved_goes_to_steven_first_and_what_he_leaves_to_the_pm(self):
        self.hub.ask(self.jid, "NOT ACHIEVED: the other job has no result")
        for _ in range(2):
            self.run_for(120)
            self.end("steven")
        self.run_for(120)
        self.assertEqual(self.roles(), ["builder", "steven", "steven", "pm"])
        self.one_event("NOT ACHIEVED")

    def test_a_flag_devops_could_not_clear(self):
        self.w._set_flag(self.jid, "devops", "npm install fails", "device:d1")
        self.run_for(60)
        self.end("pm")
        for _ in range(2):
            self.run_for(120)
            self.end("devops")
        self.run_for(120)
        self.one_event("devops could not clear devops in 2 tries: npm install fails")
        self.assertEqual(self.roles(), ["builder", "pm", "devops", "devops", "pm"])

    def test_every_other_reason_of_the_listener(self):
        """recover, qa_watch and ci_watch all end in _ask_owner."""
        job = self.hub.job(self.jid)
        for _ in range(3):
            self.assertTrue(self.L._ask_owner(self.jid, job, "QA Kevin recorded no verdict on x in 2 tries"))
        self.run_for(300)
        self.one_event("QA Kevin recorded no verdict")

    def test_an_item_of_the_listener_holds_the_job_like_a_helpmee(self):
        job = self.hub.job(self.jid)
        self.assertFalse(self.L._flag_up(job, ("helpmee",)))
        self.L._ask_owner(self.jid, job, "nobody can finish it")
        self.assertTrue(self.L._flag_up(job, ("helpmee",)))
        self.assertFalse(self.L._flag_up(job, ("stalled",)))

    def test_an_owner_step_holds_nothing(self):
        self.keep("owner-step", "Buy a domain", {"title": "Buy a domain"})
        self.assertFalse(self.L._flag_up(self.hub.job(self.jid), ("helpmee",)))

    def test_a_helpmee_flag_starts_the_pm_and_his_own_does_not(self):
        self.w._set_flag(self.jid, "helpmee", "PM: which plan do we pay for?", "device:d1")
        self.run_for(120)
        self.assertEqual(self.pms(), [])
        self.w._clear_flag(self.jid, "helpmee", "person:owner")
        self.w._set_flag(self.jid, "helpmee", "cannot reach the staging db", "device:d1")
        self.run_for(120)
        self.assertEqual(self.kinds_of_pms(), ["helpmee"])

    def test_a_kept_item_the_pm_leaves_twice_is_raised_by_the_system(self):
        name = self.keep()
        self.left_by_the_pm()
        self.assertEqual(self.kinds_of_pms(), ["owner", "owner"])
        self.assertIn("Event owner:%s: " % name, self.said(0))
        (f,) = self.helpmees()
        self.assertEqual((f["job_id"], f["reason"].startswith("PM limit: project manager: ")), (self.jid, True))
        self.assertIn("the staging host is gone", f["reason"])
        self.assertEqual(self.items(), {})
        self.run_for(1200)
        self.assertEqual((len(self.pms()), len(self.helpmees())), (2, 1))

    def test_the_owner_gets_the_right_form_from_the_system_too(self):
        body = {"repo": "me/app", "tip": "a" * 40, "target": "b" * 40, "commits": [], "why": "x"}
        asked = []
        self.hub.ask_branch_repair = lambda jid, b: asked.append((jid, b))
        self.keep("branch-repair", "Move the branch back", body)
        self.left_by_the_pm()
        ((jid, sent),) = asked
        self.assertEqual((jid, dict(sent, why="x"), self.items()), (self.jid, body, {}))
        self.assertRegex(sent["why"], r"^PM limit: project manager: .*\n\nx$")
        self.keep("owner-step", "Buy a domain", {"title": "Buy a domain", "steps": "1. buy", "blocks": "x", "fingerprint": "buy"})
        self.left_by_the_pm()
        self.assertEqual([t["title"] for t in self.w.owner_todos], ["Buy a domain"])
        self.keep("connection", "connection AWS: it is gone.")
        self.left_by_the_pm()
        self.assertTrue(self.helpmees()[0]["reason"].startswith("connection AWS: "), "the hub clears it by that name")

    def test_an_open_helpmee_only_delays_it(self):
        self.keep()
        self.w._set_flag(self.jid, "helpmee", "PM: which plan?", "device:d1")
        self.left_by_the_pm()
        self.assertEqual((len(self.helpmees()), len(self.items())), (1, 1))
        self.w._clear_flag(self.jid, "helpmee", "person:owner")
        self.run_for(4000)
        self.assertEqual((len(self.helpmees()), self.items()), (2, {}))

    def asks(self, ref):
        self.act("escalate", "--job", self.jid, "--question", ref, "--text", "Pay it", "--why", "the trial ended",
                 "--tried", "the free plan", "--recommend", "the small plan")

    def test_what_the_pm_could_not_send_yet_goes_out_when_the_other_helpmee_clears(self):
        name = self.keep()
        self.run_for(120)
        self.w._set_flag(self.jid, "helpmee", "PM: which host?", "device:d1")
        self.asks(name)
        self.end("pm")
        self.restart_listener()
        self.run_for(600)
        self.assertEqual((len(self.helpmees()), self.kinds_of_pms().count("owner")), (1, 1))
        self.w._clear_flag(self.jid, "helpmee", "person:owner")
        self.run_for(120)
        self.assertTrue(self.helpmees()[-1]["reason"].startswith("PM: Pay it\nWhy: the trial ended\nTried: the free plan\n"))
        self.assertIn("the staging host is gone", self.helpmees()[-1]["reason"])
        self.assertEqual((self.items(), self.kinds_of_pms().count("owner")), ({}, 1))

    def test_a_kept_message_ends_with_its_question(self):
        self.hub.ask(self.jid, owner_path.mark("sign-in", "Sign in to x.test"), audience="steven")
        qid = self.w.questions[-1]["id"]
        self.run_for(120)
        self.w._set_flag(self.jid, "helpmee", "PM: which host?", "device:d1")
        self.asks(qid)
        self.end("pm")
        self.assertEqual(list(self.items()), [qid])
        q = next(q for q in self.w.questions if q["id"] == qid)
        q.update(answer="not needed", answered_at="2026-01-01T00:00:00Z")
        self.w._clear_flag(self.jid, "helpmee", "person:owner")
        self.run_for(120)
        self.assertEqual(self.items(), {})
        self.assertFalse([f for f in self.helpmees() if "Pay it" in f["reason"]])

    def test_items_survive_a_restart_and_a_cancelled_jobs_item_is_dropped(self):
        name = self.keep()
        self.restart_listener()
        self.run_for(120)
        self.assertEqual(self.kinds_of_pms(), ["owner"])
        self.end("pm")
        self.closed(self.jid, "cancelled")
        self.run_for(300)
        self.assertEqual((self.items(), self.helpmees()), ({}, []), name)

    def test_an_item_of_a_done_job_is_not_lost(self):
        """The leaked key still has to be rotated: the hub takes no HELPMEE of a done job, so the owner gets a to-do."""
        self.keep(text="rotate the leaked key")
        self.closed(self.jid, "done")
        self.left_by_the_pm(3)  # a project also has its review run
        self.assertEqual(self.kinds_of_pms().count("owner"), 2)
        (todo,) = [t for t in self.w.owner_todos] or [{"steps": f["reason"]} for f in self.helpmees()]
        self.assertIn("rotate the leaked key", todo["steps"])
        self.assertEqual(self.items(), {})
        self.run_for(4000)
        self.assertEqual(len(self.w.owner_todos) + len(self.helpmees()), 1)

    def test_a_kept_message_of_a_job_that_got_done_goes_out(self):
        name = self.keep()
        self.run_for(120)
        self.w._set_flag(self.jid, "helpmee", "PM: which host?", "device:d1")
        self.asks(name)
        self.end("pm")
        self.w._clear_flag(self.jid, "helpmee", "person:owner")
        self.closed(self.jid, "done")
        self.run_for(4000)
        self.assertEqual(self.items(), {})
        said = [t["steps"] for t in self.w.owner_todos] + [f["reason"] for f in self.helpmees()]
        self.assertEqual(len([t for t in said if "Pay it" in t and "the staging host is gone" in t]), 1, said)

    def test_a_browser_question_raised_as_a_flag_is_found_by_its_gate_and_is_no_new_event(self):
        text = browser_gate.SIGN_IN + ": a sign-in page"
        self.keep("sign-in", text)
        self.left_by_the_pm()
        (f,) = self.helpmees()
        waits = browser_gate.waiting(self.hub.job(self.jid))
        self.assertEqual((waits and waits["id"], waits and waits["open"]), (f["id"], True))
        self.run_for(1200)
        self.assertEqual(self.kinds_of_pms(), ["owner", "owner"], "the PM does not get his own HELPMEE back")

    def test_a_qualifiers_question_is_found_after_the_listener_forgot_who_asked(self):
        self.w.jobs[self.jid].update(state="qualifying")
        self.hub.ask(self.jid, owner_path.mark("question", "Which shop?"), audience="steven")
        self.w.jobs[self.jid].update(state="needs_answers", holder=None, lease_expires_at=None)
        self.L.qsteven.clear()
        self.run_for(120)
        self.assertIn("Which shop?", self.said())

    def test_items_that_wait_together_share_a_run(self):
        self.w._set_flag(self.jid, "stalled", "no activity", "device:d1")
        self.run_for(60)
        for n in range(3):
            owner_path.keep(self.sd, self.w.jobs[self.jid], "helpmee", "problem %d" % n)
        self.run_for(60)
        self.end("pm")
        self.run_for(120)
        self.assertEqual(self.kinds_of_pms(), ["stalled", "owner"])
        for name, item in self.items().items():
            self.assertIn(name, self.said())
            self.assertIn(item["text"], self.said())

    def test_a_hub_before_the_mark_still_ends_at_the_owner(self):
        self.w.owner_path = False
        self.hub.ask(self.jid, "please pay for the API plan with the credit card")
        self.run_for(60)
        self.left_by_the_pm()
        (q,) = self.w.open_questions(self.jid)
        self.assertEqual(q["audience"], "owner")
        self.assertIn("credit card", q["text"])

    def test_the_watchdog_leaves_a_job_that_waits_for_the_pm_alone(self):
        self.hub.ask(self.jid, owner_path.mark("helpmee", "a login"), audience="steven")
        job = self.hub.job(self.jid)
        self.assertIsNone(watchdog.verdict(job, None, {}, self.w.now + 10 ** 5, None))


class ProjectListener(ListenerWays, test_board_pm.ManagedProject, test_board_pm.PmCase):
    standing = False

    def test_an_unreadable_mode_keeps_the_item(self):
        self.L.project_modes.clear()
        read, self.hub.get_project = self.hub.get_project, lambda *a: (_ for _ in ()).throw(HubError("down", 503))
        job = self.hub.job(self.jid)
        self.assertFalse(self.L._ask_owner(self.jid, job, "QA Kevin recorded no verdict"), "the caller tries again")
        self.hub.get_project = read
        self.assertTrue(self.L._ask_owner(self.jid, job, "QA Kevin recorded no verdict"))
        self.nothing_for_the_owner()

    def test_a_project_that_lost_its_pm_gives_the_item_to_the_owner(self):
        self.w.projects[self.board]["mode"] = "classic"
        self.run_for(1200)
        self.keep()
        self.run_for(120)
        self.assertEqual((len(self.helpmees()), self.pms()), (1, []))


class StandingListener(ListenerWays, test_board_pm.PmCase):
    def test_the_heartbeat_tells_the_hub_that_standing_boards_have_a_pm(self):
        self.run_for(120)
        self.assertEqual(self.w.units, {"standing-board-pm": "active"})
        self.L = self.pm_listener(standing_board_pm=False)
        self.run_for(120)
        self.assertEqual(self.w.units, {})


class OwnersWords:
    """Step 7: what the owner says on a job still reaches its agent by itself, with a PM on the board. No PM run in between."""

    def resumed(self, *said):
        self.assertEqual(self.roles()[-1], "builder", (self.roles(), self.logs))
        for text in said:
            self.assertIn(text, self.launcher.launched[-1][0].stdin)

    def test_the_owners_answer_to_a_raised_question_resumes_the_builder(self):
        jid = self.building()
        self.hub.ask(jid, "please pay for the API plan with the credit card")
        self.run_for(60)
        self.end("builder")
        self.run_for(60)
        if self.pms():  # before the change the owner had the question already
            (q,) = self.w.open_questions(jid)
            self.act("escalate", "--job", jid, "--question", q["id"], "--text", "Pay it", "--why", "money", "--tried", "the free plan",
                     "--recommend", "the small plan")
            self.end("pm")
        (q,) = self.w.open_questions(jid, "owner")
        self.w.person_answer(q["id"], "Take the small plan, it is paid")
        self.run_for(120)
        self.resumed("Take the small plan, it is paid")
        self.assertEqual(self.w.open_questions(jid), [])
        self.assertLessEqual(len(self.pms()), 1)

    def test_a_helpmee_the_owner_clears_resumes_the_builder(self):
        jid = self.building()
        self.w._set_flag(jid, "helpmee", "PM limit: sign in to the shop", "device:d1")
        self.run_for(60)
        self.end("builder")
        self.run_for(60)
        self.w.person_clear_flag(jid, "helpmee")
        self.run_for(200)
        self.resumed()
        self.assertEqual(self.pms(), [])

    def test_a_chat_message_is_an_order_to_the_pm(self):
        self.waiting()
        self.run_for(40)
        self.w.owner_message(self.board, "Stop the docs job")
        self.run_for(60)
        self.assertEqual(self.kinds_of_pms(), ["message"])
        self.assertIn("Stop the docs job", self.said())


class ProjectOwnersWords(OwnersWords, test_board_pm.ManagedProject, test_board_pm.PmCase):
    pass


class StandingOwnersWords(OwnersWords, test_board_pm.PmCase):
    pass


class PlanningAsksTheOwner(setup_of(test_board_pm.PlanDrive)):
    """Before Start project the planner talks to the owner: nothing of it waits for the PM."""

    def test_the_planners_question_is_the_owners_at_once(self):
        jid, qid = self.asks("Which goal comes first?", project_role="plan", agent="managed-planner")
        self.assertEqual([q["id"] for q in self.w.open_questions(jid, "owner")], [qid])
        self.assertEqual((self.pms(), self.helpmees()), ([], []))
        self.w.person_answer(qid, "The shop")
        self.run_for(5)
        self.assertEqual(self.w.jobs[jid]["state"], "qualifying")


class NoPmListener(test_board_pm.PmCase):
    """Each board without a PM: the owner hears it from the listener itself, as before."""

    def owner_hears(self, **board):
        jid = self.building(**board)
        self.hub.ask(jid, "please pay for the API plan with the credit card")
        self.run_for(120)
        (q,) = self.w.open_questions(jid)
        self.assertEqual((q["audience"], self.pms(), self.w.active_flag(jid, "helpmee") is not None), ("owner", [], True), self.logs)
        self.assertIn("credit card", q["text"])

    def test_no_board(self):
        self.owner_hears(board_id=None)

    def test_a_classic_project(self):
        pid = self.w.create_project("personal", "Old", ["me/app"], state="active")
        self.w.projects[pid]["mode"] = "classic"
        self.owner_hears(board_id=None, project_id=pid, project_role="change", drive="auto")

    def test_standing_board_pm_off(self):
        self.L = self.pm_listener(standing_board_pm=False)
        self.owner_hears()

    def test_a_hub_before_the_board_routes(self):
        self.hub.board_messages = lambda: (_ for _ in ()).throw(HubError("no route", 404))
        self.L = self.pm_listener()
        self.owner_hears()


class KitUpdate(test_updater.Case):
    """A kit update that fails again after Devops, on a board with a PM."""

    def test_the_repeat_goes_to_the_pm(self):
        self.advance("ops-qol-agents")
        self.run.rc[("./install.sh",)] = 1
        self.go()
        state.update(self.sd, listener={"pm_routes": True})
        self.hub.job = lambda jid: {"id": jid, "flow": "v3", "board_id": "hub-fixes", "state": "building", "questions": []}
        self.go()
        self.go()
        self.assertEqual([f for f in self.hub.flags if f[1] == "helpmee"], [])
        (item,) = owner_path.items(self.sd).values()
        self.assertEqual((item["job"], item["kind"]), ("b1", "helpmee"))
        self.assertIn("still fails after a devops fix", item["text"])


if __name__ == "__main__":
    unittest.main()
