"""`opsctl concierge route`: a request split into parts, each with its lane and why (hub contract v3.92)."""
import unittest

from tests.test_console_cli import FakeHub, FakeTurn

try:
    from opsctl import concierge_cli
except ImportError:  # red
    concierge_cli = None

UUID = "5e0a1c22-1111-4222-8333-444455556666"
OPEN = {
    "personal": [{"id": "aa11bb22-0000-4000-8000-000000000001", "repo": "me/budget-app"}],
    "work": [{"id": "cc33dd44-0000-4000-8000-000000000002", "repo": "acme/billing"},
             {"id": "ee55ff66-0000-4000-8000-000000000003", "repo": "me/budget-app"}],
    "hub": [],
}


class Turn(FakeTurn):
    def call(self, method, path, body=None):
        self.hub.calls.append((self.token, method, path, body))
        lane, rest = path[len("/concierge/lanes/"):].split("/", 1)
        if rest == "jobs?open=1&fields=summary":
            return 200, OPEN[lane]
        if rest == "jobs/" + UUID and lane == "hub":
            return 200, {"id": UUID, "lane": "hub"}
        return 403, {"error": "wrong_lane"}


class TestRoute(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(concierge_cli, "opsctl.concierge_cli is missing")
        self.hub = FakeHub()

    def route(self, text):
        return concierge_cli.route_request(text, Turn(self.hub, "t"))

    def lanes(self, text):
        return [(p["lane"], p["text"]) for p in self.route(text)]

    def test_a_request_for_three_lanes_gives_three_parts_each_with_its_reason(self):
        parts = self.route("in work retry job abc and on hub add a test to ops-hub; also check my canvas")
        self.assertEqual([(p["lane"], p["text"]) for p in parts], [
            ("work", "in work retry job abc"), ("hub", "on hub add a test to ops-hub"), ("personal", "check my canvas")])
        self.assertTrue(all(p["why"] for p in parts))

    def test_explicit_phrases_name_the_lane(self):
        for text, lane in (("hub: what is running?", "hub"), ("What is blocked in the work lane?", "work"),
                           ("ask the Personal console for my list", "personal"), ("On hub, approve it", "hub")):
            with self.subTest(text):
                self.assertEqual(self.lanes(text), [(lane, text)])
        self.assertEqual(self.hub.calls, [])  # an explicit lane needs no hub read

    def test_the_verb_and_the_place_work_name_no_lane(self):
        for text, lane in (("on hub, fix the login button and get it to work", "hub"),
                           ("on hub, make it build and work", "hub"),
                           ("check my canvas and make the sync to work", "personal"),
                           ("cancel aa11bb22. I will be at work", "personal"),
                           ("get the budget app to work again", None),
                           ("I have to work tonight", None),
                           ("fix the button in work mode", None),
                           ("I'm done for work today, check my canvas", "personal"),
                           ("add a tab for work in personal-planner", "hub"),
                           ("fix the button on the work page", None),
                           ("the app crashes on my work laptop, fix it in personal-planner", "hub"),
                           ("build a small tool for personal use", None)):
            with self.subTest(text):
                self.assertEqual(self.lanes(text), [(lane, text)])

    def test_a_lane_that_is_told_or_asked_is_named(self):
        self.assertEqual(self.lanes("ask work what is failing, and tell hub to retry"),
                         [("work", "ask work what is failing"), ("hub", "tell hub to retry")])
        for text, lane in (("send it to hub", "hub"), ("On the hub approve it", "hub"),
                           ("what is open in my work?", "work"), ("pass this to the work console", "work"), ("Work.", "work")):
            with self.subTest(text):
                self.assertEqual(self.lanes(text), [(lane, text)])

    def test_a_bare_lane_name_goes_on_from_the_lane_before_it(self):
        self.assertEqual([x[0] for x in self.lanes("what is open in the hub lane and work?")], ["hub", "work"])

    def test_a_part_that_names_two_lanes_is_not_guessed(self):
        self.assertEqual(self.lanes("in hub approve it, in work reject it"),
                         [(None, "in hub approve it, in work reject it")])
        self.assertEqual(self.lanes("ask work and personal what's failing"),
                         [("work", "ask work"), (None, "personal what's failing")])
        self.assertEqual(self.lanes("what is blocked in personal, work and hub"),
                         [(None, "what is blocked in personal, work"), ("hub", "hub")])
        self.assertEqual(self.lanes("is anything waiting in work or hub?"), [(None, "is anything waiting in work or hub?")])
        self.assertEqual(self.lanes("on hub, work on the header"), [("hub", "on hub, work on the header")])

    def test_an_explicit_lane_wins_over_a_repo_and_a_personal_word(self):
        self.assertEqual(self.lanes("in work add my canvas export to ops-hub")[0][0], "work")

    def test_a_job_id_takes_its_lane_from_the_hub(self):
        self.assertEqual(self.lanes("cancel cc33dd44")[0][0], "work")
        self.assertEqual(self.lanes("retry job " + UUID)[0][0], "hub")
        self.assertEqual(self.lanes("retry job 99999999")[0][0], None)

    def test_a_repo_name_takes_hub_repos_first_then_its_newest_open_job(self):
        self.assertEqual(self.lanes("add a button to personal-planner"), [("hub", "add a button to personal-planner")])
        self.assertEqual(self.lanes("add a button in personal planner")[0][0], "hub")
        self.assertEqual(self.lanes("fix the total in billing")[0][0], "work")

    def test_a_repo_with_open_jobs_in_two_lanes_is_not_guessed(self):
        part = self.route("fix the chart in budget-app")[0]
        self.assertIsNone(part["lane"])
        self.assertIn("personal and work", part["why"])

    def test_a_repo_with_no_open_job_has_no_lane(self):
        self.assertEqual(self.lanes("fix the chart in old-app"), [(None, "fix the chart in old-app")])

    def test_personal_words(self):
        for w in ("canvas", "email", "course", "homework", "scholarship", "Emails"):
            with self.subTest(w):
                self.assertEqual(self.lanes("look at my %s today" % w)[0][0], "personal")

    def test_a_part_nobody_can_place_has_no_lane(self):
        parts = self.route("add a dark mode")
        self.assertEqual([(p["lane"], p["text"]) for p in parts], [(None, "add a dark mode")])
        self.assertTrue(parts[0]["why"])
        self.assertEqual(self.lanes("work on the header")[0][0], None)

    def test_parts_split_only_where_another_lane_starts(self):
        self.assertEqual(self.lanes("in work retry job abc and tell me why it failed"),
                         [("work", "in work retry job abc and tell me why it failed")])
        self.assertEqual(self.lanes("check my canvas and my email"), [("personal", "check my canvas and my email")])
        self.assertEqual([x[0] for x in self.lanes("Add a dark mode. In work, cancel the login job.")], [None, "work"])
        self.assertEqual(self.lanes("what is open in work and hub?"), [("work", "what is open in work"), ("hub", "hub?")])


if __name__ == "__main__":
    unittest.main()
