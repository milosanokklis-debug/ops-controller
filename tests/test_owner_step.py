"""`opsctl job owner-step`: a step only the owner can do becomes a to-do on the hub (opsctl/jobcli.py)."""
import io
import os
import unittest

from opsctl import jobcli
from tests.fakes import tmpdir
from tests.memhub3 import World

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STEPS = "1. Open https://dash.example.com\n2. Click Create key\n3. Paste it into the settings page"


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tmpdir()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.w = World()
        self.hub = self.w.device("d1", "personal")
        self.jid = self.w.create_job("personal", "me/app", "Add mail", "Add it", state="building", handoff="# H")

    def step(self, title="Create the mail account", steps=STEPS, blocks="No mail is sent", role="builder"):
        path = os.path.join(self.dir, "steps.md")
        with open(path, "w") as f:
            f.write(steps)
        out = io.StringIO()
        rc = jobcli.main(["owner-step", "--title", title, "--steps-file", path, "--blocks", blocks],
                         env={"OPSCTL_JOB_ID": self.jid, "OPSCTL_ROLE": role, "OPSCTL_STATE_DIR": self.dir,
                              "OPSCTL_SETTINGS": os.path.join(self.dir, "settings.json")}, hub=self.hub, out=out)
        return rc, out.getvalue()


class OwnerStep(Case):
    def test_a_builder_records_one_open_to_do_and_a_repeat_adds_none(self):
        rc, out = self.step()
        self.assertEqual(rc, 0, out)
        t = self.w.owner_todos[0]
        self.assertEqual((t["job_id"], t["state"], t["title"], t["steps"], t["blocks"]),
                         (self.jid, "open", "Create the mail account", STEPS, "No mail is sent"))
        self.assertIn(t["id"], out)
        self.assertEqual(self.step(title="create the  mail account.")[0], 0)
        self.assertEqual(len(self.w.owner_todos), 1)
        self.step(title="Verify the domain")
        self.assertEqual(len(self.w.owner_todos), 2)

    def test_text_that_holds_a_secret_is_refused_and_nothing_is_sent(self):
        token = "ghp_" + "x" * 36
        for kw in ({"steps": "1. Paste %s" % token}, {"title": "Use %s" % token}, {"blocks": "API_KEY=abc123"}):
            with self.subTest(kw=list(kw)):
                rc, out = self.step(**kw)
                self.assertEqual(rc, 2)
                self.assertIn("secret", out)
                self.assertNotIn(token, out)
        self.assertNotIn("add_owner_todo", {c[0] for c in self.hub.calls})

    def test_a_title_without_letters_or_digits_is_refused(self):
        self.assertEqual(self.step(title="!!!")[0], 2)
        self.assertEqual(self.w.owner_todos, [])

    def test_builders_devops_and_the_taskmaster_may_and_no_other_role(self):
        for role in jobcli.ROLE_CMDS:
            with self.subTest(role=role):
                self.assertEqual(self.step(role=role)[0], 0 if role in ("builder", "devops", "taskmaster") else 2)

    def test_a_hub_without_to_dos_says_where_to_put_the_step(self):
        self.w.check_routes = False
        rc, out = self.step()
        self.assertEqual(rc, 1)
        self.assertIn("opsctl job progress", out)


class AgentTexts(unittest.TestCase):
    def test_the_agents_record_an_owner_step_with_the_command_and_never_only_in_text(self):
        for name in ("shared/hub-builder", "builder", "ui-builder", "local-builder", "devops"):
            with self.subTest(agent=name):
                with open(os.path.join(ROOT, "agents", name + ".md"), encoding="utf-8") as f:
                    text = " ".join(f.read().split())
                self.assertIn("opsctl job owner-step --title", text)
                self.assertIn("never only in a PR, a doc or a progress note", text)
