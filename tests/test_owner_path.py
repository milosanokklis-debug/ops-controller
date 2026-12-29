"""Job aa34a934: on a board with a project manager (PM) every way to the owner goes through the PM (docs/hub/pm.md,
"Ways to the owner")."""
import ast
import glob
import os
import re
import unittest
from unittest import mock

from opsctl import browser_gate, browser_session, imagegen, jobcli, newrepo, state
from opsctl.hub import HubError
from tests import test_art_direction, test_jobcli, test_owner_action
from tests.memhub3 import marked

try:
    from opsctl import owner_path
except ImportError:  # red: the module does not exist yet
    owner_path = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOC = os.path.join(ROOT, "docs", "hub", "pm.md")
HEADING = "## Ways to the owner"
OWNER_CALLS = {"add_owner_todo", "ask_branch_repair", "propose_project", "propose_efficiency", "_ask_owner", "_pm_helpmee",
               "raise_question", "ask_for_the_pm"}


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
    """{(file, function)} of every call in opsctl/ that can reach the owner; the hub client itself only carries them."""
    found = set()
    for path in glob.glob(os.path.join(ROOT, "opsctl", "**", "*.py"), recursive=True):
        name = os.path.relpath(path, ROOT)
        if name == "opsctl/hub.py":
            continue
        with open(path) as f:
            tree = ast.parse(f.read())
        for fn in ast.walk(tree):
            if isinstance(fn, ast.FunctionDef) and any(isinstance(n, ast.Call) and _reaches_owner(n) for n in ast.walk(fn)):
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
        self.assertIsNotNone(owner_path, "opsctl.owner_path is missing")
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
            self.handed((0, "project manager" + self.run_(*ask)[1]), "new-repo", "me/launcher")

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

    def test_steven_cannot_answer_what_only_the_owner_decides(self):
        self.building()
        for kind in ("new-repo", "direction", "sign-in", "confirm", "branch-repair", "ref-delete", "connection"):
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
        self.handed((0, "project manager" + self.direction(*self.options())[1]), "direction", "Which look?")

    def test_failed_images(self):
        self.as_builder()
        failed = ("builder", "direction", "--round", "1", "--failed", "no login")
        self.handed(self.run_(*failed), "direction", test_art_direction.FAILED % "no login", rc=3)
        self.handed((0, "project manager" + self.run_(*failed)[1]), "direction", "no login")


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
        kind, args, _ = owner_path.marked(self.w.open_questions(self.jid)[0])
        self.assertEqual(args, {"repo": "me/app", "to": self.one[:10], "why": "A test file was committed"})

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


if __name__ == "__main__":
    unittest.main()
