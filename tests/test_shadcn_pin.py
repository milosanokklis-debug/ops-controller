import json
import re
import unittest
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent / "plugins" / "kit-design"


class ShadcnPinTest(unittest.TestCase):
    def test_skill_uses_only_the_mcp_pin(self):
        mcp = json.loads((KIT / ".mcp.json").read_text())
        pin = next(a for a in mcp["mcpServers"]["shadcn"]["args"] if a.startswith("shadcn@"))
        found = 0
        for f in (KIT / "skills" / "shadcn").rglob("*.*"):
            if f.suffix not in (".md", ".json", ".yaml", ".yml"):
                continue
            for ref in re.findall(r"shadcn@[\w.\-]+", f.read_text()):
                found += 1
                self.assertEqual(ref, pin, f"{f}: {ref} != {pin}")
        self.assertGreater(found, 0)
