"""Every settings.json key (settings.DEFAULTS) is documented in the README and in opsctl/settings.py's docstring."""
import os
import unittest

from opsctl import settings

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SettingsDocTest(unittest.TestCase):
    def test_readme_names_every_key(self):
        with open(os.path.join(ROOT, "README.md")) as f:
            readme = f.read()
        self.assertEqual([k for k in settings.DEFAULTS if "`%s`" % k not in readme], [])

    def test_docstring_names_every_key(self):
        self.assertEqual([k for k in settings.DEFAULTS if '"%s"' % k not in settings.__doc__], [])
