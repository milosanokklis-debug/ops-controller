"""A role launched from the role table (opsctl/roles.json) and, beside it, every classic launch unchanged.

tests/fixtures/classic_launch.json holds classic() as recorded before the table existed. A change to a classic launch
that is meant to happen records it again:
python3 -c "import json; from tests import test_managed_launch as t; print(json.dumps(t.classic(), indent=1, sort_keys=True))"
"""
import json
import os
import re
import tempfile
import unittest

from opsctl import agents

HERE = os.path.dirname(os.path.abspath(__file__))
SID = "11111111-1111-4111-8111-111111111111"
PR = "https://github.com/me/app/pull/7"


def job(**kw):
    return dict({"id": "j1", "lane": "personal", "repo": "me/app", "title": "Add a page", "prompt": "Add the page.",
                 "handoff": "# Page\nStep 1.", "state": "building", "tier": "opus", "agent": "ops-builder",
                 "mode": "light", "branch": "ops/j1",
                 "progress": [{"text": "step one pushed", "step": 1, "of": 2}], "note": "a note",
                 "questions": [{"id": "q1", "text": "Which colour?", "answer": "Blue.", "answered_by": "person:me"}]}, **kw)


def classic():
    """{case: {argv, stdin, env}} of every classic role, with this checkout, temp folders and nonces normalised."""
    question = {"id": "q2", "text": "Which size?"}
    review = {"pr": PR, "sha": "9" * 40, "base": "main", "results": "ok", "context_dir": "/ctx",
              "context": [("/ctx/a.md", "rule a")], "findings_file": "/w/findings.md"}
    cases = {
        "qualifier": ("qualifier", job(state="qualifying"), {}, {}),
        "project-planner": ("qualifier", job(state="qualifying", project_role="plan", drive="plan"), {}, {}),
        "project-qualifier": ("qualifier", job(state="qualifying", project_role="section"), {}, {}),
        "builder-critical-qa": ("builder", job(mode="critical", tier="sonnet"), {"qa": True}, {"qa": True}),
        "builder-proofs": ("builder", job(handoff="# P\n## Steps\n1. **A**\n   Proof: `true`\n"), {}, {}),
        "steven": ("steven", job(), {"question": question}, {}),
        "steven-qualifier": ("steven", job(state="needs_answers"),
                             {"questions": [question], "skipped": [({"id": "q3"}, "money")]}, {}),
        "devops": ("devops", job(), {"flag": {"kind": "devops", "reason": "CI is red"}, "extra": "## Facts\nslot"}, {}),
        "qa-kevin": ("qa-kevin", job(), {"review": review}, {}),
        "scribe": ("scribe", job(project_id="p1"), {"extra": "merged"}, {}),
        "manager": ("manager", job(project_id="p1"), {"extra": "failed"}, {}),
        "taskmaster": ("taskmaster", job(), {"extra": "facts"}, {}),
        "auditor": ("auditor", job(auditor="hub-audit"), None, {}),
    }
    cases.update({"builder:" + name: ("builder", job(agent=name), {}, {}) for name in agents.BUILDERS})
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        state, home = os.path.join(tmp, "state"), os.path.join(tmp, "home")
        cwd = os.path.join(state, "local", "j1")
        for d in (cwd, os.path.join(state, "local", "j2"), os.path.join(state, "runs"), home):
            os.makedirs(d)
        base = {"PATH": "/usr/bin", "HOME": home}

        def normal(v):
            text = json.dumps(v).replace(tmp, "<tmp>").replace(agents.HERE, "<repo>")
            return json.loads(re.sub(r"(<<<data:[^>]*?:|<<<end:)[0-9a-f]{12}>>>", r"\1nonce>>>", text))

        for name, (role, j, asked, flags) in cases.items():
            text = "Audit." if asked is None else agents.prompt(role, j, env=base, **asked)
            start = {"session_id": SID}
            for kind in ("start", "resume") if role == "builder" else ("start",):
                if kind == "resume":
                    start = {"resume": SID}
                    text = agents.resume_prompt(role, j, answered=j["questions"], extra="again", env=base, **flags)
                cmd = agents.command(role, j, cwd=cwd, text=text, env=base, add_dirs=["/w2"], state_dir=state, **start,
                                     **flags)
                out["%s %s" % (name, kind)] = normal({"argv": cmd.argv, "stdin": cmd.stdin.split("\n"),
                                                      "env": agents.env(base, role, "j1", state, gh_token="t", job=j)})
    return out


class ClassicLaunchTest(unittest.TestCase):
    maxDiff = 4000

    def test_every_classic_launch_is_the_recorded_one(self):
        with open(os.path.join(HERE, "fixtures", "classic_launch.json"), encoding="utf-8") as f:
            recorded = json.load(f)
        now = classic()
        self.assertEqual(sorted(now), sorted(recorded))
        for name in recorded:
            with self.subTest(name):
                self.assertEqual(now[name], recorded[name])


if __name__ == "__main__":
    unittest.main()
