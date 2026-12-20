"""QA Kevin's policy: when a job needs him, his reserved progress entries, and the lane's required-context folder."""
import os
import unittest

from opsctl import config, gate, settings
from tests.fakes import tmpdir

try:
    from opsctl import qa
except ImportError:  # red: the module does not exist yet
    qa = None

PR = "https://github.com/me/app/pull/4"
A, B = "a" * 40, "b" * 40


PROOFS = [{"kind": "qa", "step": "qa", "sha": A, "exit_code": 0}]  # a qa proof record at A


def job(*texts, **kw):
    j = {"id": "j1", "lane": "work", "agent": "ops-builder", "progress": [{"text": t} for t in texts]}
    j.update(kw)
    return j


class RequiredTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(qa, "opsctl.qa is missing")
        self.s = dict(settings.DEFAULTS)

    def test_AC_1_1_work_lane_needs_kevin_and_the_setting_cannot_turn_him_off(self):
        self.assertTrue(qa.required(job(), self.s))
        self.assertTrue(qa.required(job(), dict(self.s, qa_kevin=False)))

    def test_AC_1_1_personal_lane_needs_him_only_with_the_setting(self):
        self.assertFalse(qa.required(job(lane="personal"), self.s))
        self.assertTrue(qa.required(job(lane="personal"), dict(self.s, qa_kevin=True)))

    def test_AC_1_1_a_job_without_a_lane_reads_the_settings_lane(self):
        self.assertTrue(qa.required(job(lane=None), dict(self.s, lane="work")))
        self.assertFalse(qa.required(job(lane=None), dict(self.s, lane="personal")))

    def test_AC_1_1_local_builder_jobs_never_need_him(self):
        self.assertFalse(qa.required(job(agent="local-builder"), dict(self.s, qa_kevin=True)))

    def test_AC_1_1_qa_kevin_defaults_off_and_must_be_a_bool(self):
        self.assertIs(settings.DEFAULTS["qa_kevin"], False)
        with tmpdir() as d:
            env = {"OPSCTL_SETTINGS": os.path.join(d, "settings.json")}
            self.assertIs(settings.save(env, qa_kevin=True)["qa_kevin"], True)
            self.assertIs(settings.load(env)["qa_kevin"], True)
            with self.assertRaises(settings.SettingsError):
                settings.save(env, qa_kevin="yes")


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(qa, "opsctl.qa is missing")

    def test_AC_1_2_pass_at_the_head_holds_nothing(self):
        j = job(qa.request_entry(PR, A), qa.verdict_entry("PASS", PR, A))
        self.assertEqual(qa.verdict_entry("PASS", PR, A), "qa: verdict=PASS sha=%s pr=%s" % (A, PR))
        self.assertEqual(qa.request_entry(PR, A), "qa: request sha=%s pr=%s" % (A, PR))
        self.assertIsNone(qa.check(j, PR, A, PROOFS))

    def test_AC_1_2_pass_at_an_older_sha_is_stale(self):
        why = qa.check(job(qa.verdict_entry("PASS", PR, A)), PR, B, PROOFS)
        self.assertIn("stale", why)
        self.assertIn(A[:12], why)
        self.assertIn(B[:12], why)

    def test_AC_1_2_no_verdict_or_a_latest_fail_holds(self):
        self.assertIn("QA Kevin", qa.check(job(), PR, A, PROOFS))
        why = qa.check(job(qa.verdict_entry("PASS", PR, A), qa.verdict_entry("FAIL", PR, A)), PR, A, PROOFS)
        self.assertIn("FAIL", why)

    def test_AC_1_2_an_entry_with_text_around_it_is_not_a_verdict(self):
        """Only the exact entry counts: a results chunk that quotes a verdict line is not one."""
        j = job("results:\n" + qa.verdict_entry("PASS", PR, A), qa.verdict_entry("PASS", PR, A) + " extra")
        self.assertIsNotNone(qa.check(j, PR, A, PROOFS))

    def test_AC_1_2_pending_is_the_latest_request_with_no_verdict_at_its_sha(self):
        j = job(qa.request_entry(PR, A), qa.verdict_entry("FAIL", PR, A), qa.request_entry(PR, B))
        self.assertEqual(qa.pending(j), [(PR, B)])
        j["progress"].append({"text": qa.verdict_entry("PASS", PR, B)})
        self.assertEqual(qa.pending(j), [])

    def test_AC_1_3_qa_entries_are_reserved(self):
        self.assertTrue(gate.reserved("QA: verdict=PASS sha=%s pr=%s" % (A, PR)))
        self.assertTrue(gate.reserved("  qa: request"))
        self.assertTrue(gate.reserved("gate: review=PASS"))
        self.assertFalse(gate.reserved("qa checks next"))


class ContextFilesTest(unittest.TestCase):
    def setUp(self):
        self.assertTrue(hasattr(config, "context_files"), "config.context_files is missing")

    def test_AC_1_4_sorted_top_level_md_files_only(self):
        with tmpdir() as d:
            env = {"OPSCTL_SETTINGS": os.path.join(d, "settings.json")}
            ctx = os.path.join(d, "context")
            os.makedirs(os.path.join(ctx, "sub"))
            for n in ("b.md", "a.md", ".x.md", "c.txt", os.path.join("sub", "d.md")):
                with open(os.path.join(ctx, n), "w") as f:
                    f.write(n)
            os.symlink(os.path.join(ctx, "a.md"), os.path.join(ctx, "link.md"))
            self.assertEqual(config.context_files(env), [os.path.join(ctx, "a.md"), os.path.join(ctx, "b.md")])

    def test_AC_1_4_missing_folder_is_empty(self):
        with tmpdir() as d:
            self.assertEqual(config.context_files({"OPSCTL_SETTINGS": os.path.join(d, "settings.json")}), [])

    def test_AC_1_4_follows_xdg_config_home(self):
        with tmpdir() as d:
            ctx = os.path.join(d, "opsctl", "context")
            os.makedirs(ctx)
            open(os.path.join(ctx, "rules.md"), "w").close()
            self.assertEqual(config.context_files({"XDG_CONFIG_HOME": d}), [os.path.join(ctx, "rules.md")])

    def test_context_sources_follow_the_context_folder(self):
        with tmpdir() as d:
            env = {"OPSCTL_SETTINGS": os.path.join(d, "settings.json")}
            ctx = os.path.join(d, "context")
            os.makedirs(ctx)
            open(os.path.join(ctx, "a.md"), "w").close()
            src = os.path.join(d, "src.md")
            open(src, "w").close()
            with open(env["OPSCTL_SETTINGS"], "w") as f:
                f.write('{"context_sources": ["%s"]}' % src)
            self.assertEqual(config.context_files(env), [os.path.join(ctx, "a.md"), src])


if __name__ == "__main__":
    unittest.main()


class UnprovenTest(unittest.TestCase):
    """Step 2: a PASS counts only with a qa proof record at its sha."""

    def test_pass_without_a_qa_proof_at_its_sha_is_unproven(self):
        j = job(qa.verdict_entry("PASS", PR, A))
        self.assertIn("unproven", qa.check(j, PR, A, []))
        self.assertIn("unproven", qa.check(j, PR, A, [{"kind": "qa", "sha": B}, {"kind": "review", "sha": A}]))
        self.assertIsNone(qa.check(j, PR, A, [{"kind": "qa", "sha": A}]))

    def test_a_done_jobs_merged_verdict_is_never_refused_after_the_fact(self):
        self.assertIsNone(qa.check(job(qa.verdict_entry("PASS", PR, A)), PR, A, None))
