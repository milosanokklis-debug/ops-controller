"""The docs name what a reader needs to use the Taskmaster: outcomes, limits, the off switch, and part 2's routes."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUTCOMES = ("confirmed", "problems", "waits_owner", "cannot_verify")


def read(name):
    with open(os.path.join(ROOT, "docs", name), encoding="utf-8") as f:
        return f.read()


def section(text, title):
    return text.split("\n## %s\n" % title, 1)[1].split("\n## ", 1)[0]


class Docs(unittest.TestCase):
    def test_the_design_names_every_outcome_and_the_off_switch(self):
        text = section(read("design.md"), "Taskmaster (hub contract v3.97)")
        for word in OUTCOMES + ("taskmaster_daily", "guards against mistakes", "check-site", "owner-step"):
            self.assertIn(word, text)

    def test_confirmed_needs_every_merged_pr_live(self):
        row = next(line for line in read("design.md").splitlines() if line.startswith("| `confirmed` |"))
        self.assertIn("every merged PR live", row)

    def test_the_owner_steps_say_how_to_turn_it_off(self):
        self.assertIn("taskmaster_daily", read("owner-steps.md"))

    def test_the_part_2_task_names_every_route_state_and_view(self):
        text = read("plans/taskmaster-website.md")
        for route in ("GET /checks", "GET /jobs/:id/check", "GET /owner-todos", "POST /owner-todos/:id/done",
                      "POST /owner-todos/:id/dismiss"):
            self.assertIn(route, text)
        for word in OUTCOMES + ("Checked by Taskmaster", "Loading", "Empty", "Error", "phone", "404"):
            self.assertIn(word, text)
