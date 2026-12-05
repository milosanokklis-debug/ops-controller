"""hub-lane-controller step 4: max_builds counts the running Builders of every opsctl instance on this user."""
import json
import os
import unittest

from opsctl import state
from tests.test_listener import Case

try:
    from opsctl import instance
except ImportError:
    instance = None


def slot(pid, role="builder", st="running"):
    return {"role": role, "state": st, "pid": pid, "session_id": "s%d" % pid}


class SiblingDirsTest(unittest.TestCase):
    def setUp(self):
        from tests.fakes import tmpdir
        self.tmp = tmpdir()
        self.addCleanup(self.tmp.cleanup)
        self.h = self.tmp.name

    def test_default_lists_the_hub_dir_before_it_exists(self):
        # the listener reads the list once at start; a hub set up later must still count
        hub = os.path.join(self.h, ".local", "state", "opsctl-hub")
        self.assertEqual(instance.sibling_state_dirs({"HOME": self.h}), [hub])

    def test_hub_sees_the_default_dir(self):
        env = {"HOME": self.h, "OPSCTL_INSTANCE": "hub"}
        instance.apply(env)
        default = os.path.join(self.h, ".local", "state", "opsctl")
        os.makedirs(default)
        os.makedirs(env["OPSCTL_STATE_DIR"])
        self.assertEqual(instance.sibling_state_dirs(env), [default])


class SiblingBuildersTest(Case):
    def sibling(self, slots):
        d = os.path.join(self.tmp.name, "sibling")
        state.save(d, {"listener": {"slots": slots}})
        return d

    def test_sibling_builders_fill_max_builds(self):
        d = self.sibling({"a": slot(901), "b": slot(902), "q": slot(903, role="qualifier"),
                          "w": slot(904, st="waiting")})
        self.alive.update({901: True, 902: True, 903: True, 904: True})
        L = self.make(max_builds=2, siblings=[d])
        self.assertFalse(L._build_room())
        self.alive.update({901: False, 902: False})
        self.assertTrue(L._build_room())

    def test_one_sibling_builder_leaves_one_slot(self):
        d = self.sibling({"a": slot(901)})
        self.alive[901] = True
        self.assertTrue(self.make(max_builds=2, siblings=[d])._build_room())
        self.assertFalse(self.make(max_builds=1, siblings=[d])._build_room())

    def test_missing_or_bad_sibling_counts_zero(self):
        bad = os.path.join(self.tmp.name, "bad")
        os.makedirs(bad)
        with open(os.path.join(bad, state.FILE), "w") as f:
            f.write("{not json")
        odd = self.sibling({"a": "x", "b": {"role": "builder", "state": "running", "pid": "zz"}})
        odd2 = os.path.join(self.tmp.name, "odd2")
        state.save(odd2, {"listener": ["no"]})
        L = self.make(max_builds=1, siblings=[os.path.join(self.tmp.name, "none"), bad, odd, odd2])
        self.assertTrue(L._build_room())


if __name__ == "__main__":
    unittest.main()
