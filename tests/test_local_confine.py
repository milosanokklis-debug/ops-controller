"""local-builder confinement: deny rules for the worktree roots and every other job's folder (a guard rail, like
the other deny rules: deny rules hold under bypassPermissions)."""
import os
import tempfile
import unittest

from opsctl import agents

SID = "0b0e7a4e-6f5c-4a43-9d47-2f3c1c9a8e11"


def job(**kw):
    j = {"id": "j7", "lane": "personal", "repo": "me/app", "title": "t", "prompt": "p", "state": "approved",
         "tier": "sonnet", "agent": "local-builder", "handoff": "h", "progress": [], "questions": []}
    j.update(kw)
    return j


class LocalConfineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "h")
        self.state = os.path.join(self.home, ".local", "state", "opsctl")
        for d in ("local/j7", "local/j8", "attachments/j7", "attachments/j8", "qualify/j9"):
            os.makedirs(os.path.join(self.state, d))
        with open(os.path.join(self.state, "state.json"), "w") as f:
            f.write("{}\n")
        self.env = {"HOME": self.home, "OPSCTL_SETTINGS": os.path.join(self.tmp.name, "none.json")}

    def tearDown(self):
        self.tmp.cleanup()

    def deny(self, role="builder", j=None, env=None, cwd=None):
        argv = agents.command(role, j or job(), cwd=cwd or os.path.join(self.state, "local", "j7"),
                              session_id=SID, env=env or self.env).argv
        return argv[argv.index("--disallowedTools") + 1:]

    def covered(self, rules, path):
        """Rules that name path (or a folder above it) for Read, Edit and Bash."""
        out = set()
        for r in rules:
            tool, _, pat = r.partition("(")
            pat = pat.rstrip(")")
            if tool in ("Read", "Edit"):
                p = pat[1:] if pat.startswith("//") else pat
                p = p[:-3] if p.endswith("/**") else p
                if path == p or path.startswith(p + "/"):
                    out.add(tool)
        if self.bash_denied(rules, "ls %s" % path):
            out.add("Bash")
        return out

    def test_AC_3_1_worktree_roots_denied(self):
        rules = self.deny()
        for p in (os.path.join(self.home, "code", ".wt"), os.path.join(self.home, "code", ".wt", "app", "j8"),
                  os.path.join(self.home, ".local", "share", "opsctl", "work")):
            self.assertEqual(self.covered(rules, p), {"Read", "Edit", "Bash"}, p)

    def test_AC_3_2_work_root_from_env(self):
        env = dict(self.env, OPSCTL_WORK_ROOT="/w")
        rules = self.deny(env=env)
        self.assertEqual(self.covered(rules, "/w/.wt"), {"Read", "Edit", "Bash"})
        self.assertEqual(self.covered(rules, os.path.join(self.home, "code", ".wt")), set())

    def test_AC_3_3_other_jobs_folders_denied_own_kept(self):
        rules = self.deny()
        s = self.state
        for p in ("local/j8", "attachments/j8", "qualify", "qualify/j9", "state.json"):
            self.assertEqual(self.covered(rules, os.path.join(s, p)), {"Read", "Edit", "Bash"}, p)
        for p in ("local/j7", "local/j7/report.md", "attachments/j7", "attachments/j7/a.png"):
            self.assertEqual(self.covered(rules, os.path.join(s, p)), set(), p)
        self.assertEqual(self.covered(rules, s), set(), "the state dir itself holds the job's own folders")

    def test_own_tmpdir_kept_other_jobs_tmp_denied(self):
        for d in ("tmp/j7", "tmp/j8"):
            os.makedirs(os.path.join(self.state, d))
        rules = self.deny()
        for p in ("tmp/j7", "tmp/j7/f.txt"):
            self.assertEqual(self.covered(rules, os.path.join(self.state, p)), set(), p)
        self.assertEqual(self.covered(rules, os.path.join(self.state, "tmp", "j8")), {"Read", "Edit", "Bash"})

    def test_AC_3_4_other_builders_and_roles_get_no_local_rules(self):
        base = self.deny("builder", job(agent="ops-builder"), cwd="/wt")
        self.assertEqual(base, agents.secret_deny(self.env) + agents.REPO_DENY)
        self.assertEqual(self.deny("builder", job(agent="ui-layout"), cwd="/wt"), base)
        self.assertEqual(self.deny("steven", job(), cwd=os.path.join(self.state, "local", "j7")),
                         agents.secret_deny(self.env) + agents.STEVEN_DENY)
        self.assertEqual(self.deny("devops", job(), cwd=os.path.join(self.state, "local", "j7")),
                         list(agents.DEVOPS_DENY))
        local = self.deny()
        self.assertEqual(local[:len(base)], base, "the secret rules come first, unchanged")
        self.assertGreater(len(local), len(base))


    def bash_denied(self, rules, cmd):
        """Claude Code's Bash(<pattern>) match: * is any text, the rest literal; the whole command or one of its
        lines."""
        import re
        for r in rules:
            if r.startswith("Bash(") and r.endswith(")"):
                rx = ".*".join(re.escape(x) for x in r[5:-1].split("*"))
                if any(re.fullmatch(rx, c, re.S) for c in [cmd] + cmd.split("\n")):
                    return True
        return False

    def test_AC_3_3_bash_rules_never_hit_the_own_folder_by_prefix(self):
        for own, other in (("j1", "j12"), ("j12", "j1")):
            os.makedirs(os.path.join(self.state, "local", own), exist_ok=True)
            os.makedirs(os.path.join(self.state, "local", other), exist_ok=True)
            rules = self.deny(j=job(id=own), cwd=os.path.join(self.state, "local", own))
            mine = os.path.join(self.state, "local", own)
            theirs = os.path.join(self.state, "local", other)
            for cmd in ("ls %s" % mine, "cat %s/report.md" % mine, 'cd "%s" && ls' % mine):
                self.assertFalse(self.bash_denied(rules, cmd), (own, cmd))
            for cmd in ("ls %s" % theirs, "cat %s/x.txt" % theirs, 'cd "%s" && ls' % theirs, "ls %s/" % theirs,
                        "cat %s;ls" % theirs, "ls %s|wc" % theirs, "ls %s>f" % theirs, "x=$(ls %s)" % theirs,
                        "ls %s&&id" % theirs, "ls %s<f" % theirs, "x=`ls %s`" % theirs, "ls %s\tx" % theirs,
                        "ls %s\nid" % theirs):
                self.assertTrue(self.bash_denied(rules, cmd), (own, cmd))

if __name__ == "__main__":
    unittest.main()
