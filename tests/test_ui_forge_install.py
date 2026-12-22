"""ui-forge lands for every lane user through setup's agents and skills steps (no second install path)."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class InstallTest(unittest.TestCase):
    def test_AC_5_1_setup_installs_ui_forge_for_both_lane_users(self):
        import argparse
        import io
        import tempfile
        from opsctl.setup import Setup
        want = ["agents/ui-forge%s.md" % r for r in ("", "-director", "-assets", "-builder", "-critic", "-fx")]
        want += ["skills/ui-forge/" + p for p in ("SKILL.md", "references/assets.md", "references/rubric.md",
                                                  "tools/gen-import.mjs", "tools/asset-check.mjs", "tools/gates.sh",
                                                  "tools/lib/cdp.mjs", "tools/lib/gen-check.mjs")]
        want += ["skills/ui-stages/" + p for p in ("art-direction.md", "tools/render.mjs", "tools/lib/cdp.mjs")]
        for user in ("agent", "work"):
            with tempfile.TemporaryDirectory() as home:
                s = Setup(argparse.Namespace(dry_run=False), {"HOME": home, "USER": user, "PATH": "/bin"},
                          io.StringIO(), here=ROOT)
                s.agents()
                s.skills()
                for rel in want:
                    got = os.path.join(home, ".claude", rel)
                    self.assertTrue(os.path.isfile(got), "%s: %s" % (user, rel))
                    with open(got) as f, open(os.path.join(ROOT, rel)) as src:
                        self.assertEqual(f.read(), src.read(), "%s: %s" % (user, rel))
