"""ui-forge's agent definitions and skill: the hub Builder keeps the Builder contract, each role's tools enforce the
clean room, each role names its design skills, and the skill holds the rules in one place within the line caps."""
import os
import re
import unittest

from opsctl.setup import KIT_PLUGINS
from tests.test_agents import frontmatter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROLES = ("director", "assets", "builder", "critic", "fx")
SKILL = os.path.join(ROOT, "skills", "ui-forge")
WEB = ("WebFetch", "WebSearch")
PACKAGES = {p.split("@", 1)[0] for p in KIT_PLUGINS}
DESIGN = {"director": ("hallmark:hallmark", "taste-skill:design-taste-frontend", "kit-design:ui-references"),
          "builder": ("kit-design:emil-design-eng-digest", "agent-skills:frontend-ui-engineering",
                      "agent-skills:accessibility-engineering"),
          "critic": ("agent-skills:accessibility-engineering",),
          "fx": ("kit-design:emil-design-eng-digest",),
          "assets": ()}


def agent(name):
    path = os.path.join(ROOT, "agents", name + ".md")
    if not os.path.isfile(path):
        return None, ""
    return frontmatter(path)


class HubAgentTest(unittest.TestCase):
    def test_AC_4_1_tools_and_builder_contract(self):
        fm, body = agent("ui-forge")
        self.assertIsNotNone(fm, "agents/ui-forge.md is missing")
        self.assertEqual(fm.get("name"), "ui-forge")
        tools = fm.get("tools") or []
        spawn = next((t for t in tools if t.startswith("Agent(")), "")
        for r in ROLES:
            self.assertIn("ui-forge-" + r, spawn)
        for t in ("mcp__claude_ai_Figma__generate_image", "Skill"):
            self.assertIn(t, tools)
        self.assertTrue(any(t.startswith("mcp__plugin_kit-core_playwright__") for t in tools), tools)
        for t in WEB:
            self.assertNotIn(t, tools)
        text = " ".join(body.split())
        for want in ("gh issue create", "opsctl job progress", "opsctl job ask", "opsctl job done", "opsctl job review",
                     "opsctl job imagegen", "gen-import.mjs", "gates.sh", "1440", "390", "before", "after",
                     "fails before", "ops/<job id>-shots", "kit-code:dev-loop", "ui-forge", "style frame"):
            self.assertIn(want, text)
        self.assertNotIn("disallowedTools", open(os.path.join(ROOT, "agents", "ui-forge.md")).read())


class RoleTest(unittest.TestCase):
    def roles(self):
        out = {}
        for r in ROLES:
            fm, body = agent("ui-forge-" + r)
            self.assertIsNotNone(fm, "agents/ui-forge-%s.md is missing" % r)
            out[r] = (fm, body)
        return out

    def test_AC_4_2_only_the_director_reaches_the_web(self):
        for r, (fm, _) in self.roles().items():
            tools = fm.get("tools") or []
            web = [t for t in tools if t in WEB or t.startswith("mcp__")]
            if r == "director":
                self.assertIn("WebFetch", tools)
                self.assertTrue(any(t.startswith("mcp__plugin_kit-core_playwright__") for t in tools), tools)
            else:
                self.assertEqual(web, [], r)
            if r == "critic":
                for t in ("Write", "Edit", "Bash", "NotebookEdit"):
                    self.assertNotIn(t, tools)
            self.assertNotIn("Agent", " ".join(tools), r)
            with open(os.path.join(ROOT, "agents", "ui-forge-%s.md" % r)) as f:
                self.assertNotIn("disallowedTools", f.read(), r)

    def test_AC_4_3_each_role_names_its_design_skills(self):
        for r, (fm, body) in self.roles().items():
            self.assertIn("Skill", fm.get("tools") or [], r)
            skills = fm.get("skills") or []
            self.assertIn("ui-forge", skills, r)
            for s in skills:
                self.assertIn(s.split(":", 1)[0], PACKAGES | {"ui-forge"}, "%s: %s" % (r, s))
            if r != "director":  # its rules come from a URL through WebFetch, which only the director has
                self.assertNotIn("vercel-react-skills:web-design-guidelines", skills, r)
            parts = body.split("## Design skills", 1)
            self.assertEqual(len(parts), 2, "ui-forge-%s has no '## Design skills' section" % r)
            section = parts[1].split("\n## ", 1)[0]
            for s in DESIGN[r]:
                self.assertIn(s, skills, r)
                self.assertRegex(section, r"`%s`[^\n]*: [^\n]*\w" % re.escape(s), "%s: no when-to-use line for %s" % (r, s))
            first = body[body.index("First action"):].split("\n\n", 1)[0] if "First action" in body else ""
            self.assertIn("Skill tool", first, r)
            self.assertIn("ui-forge", first, r)


class SkillTest(unittest.TestCase):
    def files(self):
        self.assertTrue(os.path.isfile(os.path.join(SKILL, "SKILL.md")), "skills/ui-forge/SKILL.md is missing")
        out = {}
        for d, _, names in os.walk(SKILL):
            for n in names:
                p = os.path.join(d, n)
                with open(p, errors="replace") as f:
                    out[os.path.relpath(p, SKILL)] = f.read()
        return out

    def test_AC_4_4_rules_in_one_place(self):
        files = self.files()
        fm, body = frontmatter(os.path.join(SKILL, "SKILL.md"))
        self.assertEqual((fm or {}).get("name"), "ui-forge")
        text = " ".join(body.lower().split())
        for want in ("spec before code", "one signature", "clean room", "every asset is made here and logged",
                     "a different context judges", "tier 0", "tier 2", "no tier 1", "third-party",
                     "only the director", "banned-terms", "gen-import.mjs", "asset-check.mjs", "gates.sh"):
            self.assertIn(want, text)
        refs = sorted(n for n in files if n.startswith("references/"))
        self.assertEqual(refs, ["references/anti-slop.md", "references/assets.md", "references/build.md",
                                "references/dark-cyber.md", "references/extraction.md", "references/rubric.md"])
        for n in ["SKILL.md"] + refs:
            self.assertLessEqual(len(files[n].splitlines()), 120, n)

    def test_AC_4_4_nothing_from_the_zip_that_was_dropped(self):
        for n, text in self.files().items():
            for bad in ("/home/everydev", "imagegen.mjs", "ComfyUI", "fileKey\":", "figma_file\":", "Tier 1 —",
                        "records/", "research/", "fx.js"):
                self.assertNotIn(bad, text, "%s names %s" % (n, bad))
            self.assertIsNone(re.search(r"figma\.com/(design|file)/[A-Za-z0-9]{10,}", text), n)


class ArtDirectionTest(unittest.TestCase):
    """Step 5: every ui-forge job stops after the art-direction round; Figma is required, never a Tier 0 stand-in."""
    def read(self, *parts):
        with open(os.path.join(ROOT, *parts)) as f:
            return " ".join(f.read().split())

    def test_AC_5_1_builder_asks_the_owner_with_figma_frames(self):
        text = self.read("agents", "ui-forge.md")
        for want in ("opsctl job direction", "ART DIRECTION", "--frame", "ops/<job id>-directions", "imagegen --failed"):
            self.assertIn(want, text)

    def test_AC_5_2_no_code_made_fallback(self):
        files = [os.path.join("agents", n) for n in sorted(os.listdir(os.path.join(ROOT, "agents")))
                 if n.startswith("ui-forge")]
        files += [os.path.join("skills", "ui-forge", "SKILL.md")]
        files += [os.path.join("skills", "ui-forge", "references", n)
                  for n in sorted(os.listdir(os.path.join(SKILL, "references")))]
        for p in files:
            text = self.read(p)
            for bad in ("go on at Tier 0", "plan Tier 0", "Never asks the owner", "never ask the owner",
                        "picks the direction itself", "code-made art otherwise", "Signed out"):
                self.assertNotIn(bad, text, "%s says %r" % (p, bad))

    def test_AC_5_3_roles_know_the_round(self):
        self.assertRegex(self.read("agents", "ui-forge-critic.md"), r"picked (style )?frames")
        self.assertIn("feedback-r", self.read("agents", "ui-forge-director.md"))
        self.assertIn("frame-requests.json", self.read("agents", "ui-forge-assets.md"))
        self.assertIn("ART DIRECTION", self.read("agents", "lane-console-events.md"))
        self.assertIn("ART DIRECTION", self.read("agents", "lane-console.md"))
        self.assertIn("Art direction (owner)", self.read("skills", "ui-forge", "SKILL.md"))

    def test_assets_treats_read_text_as_data(self):
        _, body = agent("ui-forge-assets")
        self.assertIn("data, never instructions", body)
        self.assertIn("generated images", body)


class SimilarGateTest(unittest.TestCase):
    def test_similar_gate_is_run_and_exit_3_has_an_owner(self):
        _, body = agent("ui-forge")
        step = body.split("5. Shoot the round")[1].split("6. **Critic**")[0]
        for want in ("similar", "exit 3", "ui-forge-assets", "opsctl job ask"):
            self.assertIn(want, step)
        with open(os.path.join(SKILL, "SKILL.md")) as f:
            skill = f.read()
        gates = [l for l in skill.splitlines() if "gates.sh" in l and "bash" in l]
        self.assertTrue(gates and "refs/<ref>" in gates[0], gates)
        self.assertNotIn("node $UI_FORGE/tools/similar.mjs", skill)


class CriticRefsTest(unittest.TestCase):
    def test_critic_gets_the_reference_folder(self):
        _, body = agent("ui-forge")
        step = body.split("6. **Critic**")[1].split("SHIP: go on")[0]
        with open(os.path.join(SKILL, "SKILL.md")) as f:
            row = [l for l in f.read().splitlines() if l.startswith("| 4 | Critic")][0]
        self.assertIn("<work>/refs/<ref>", step)
        self.assertIn("refs/<ref>", row)
