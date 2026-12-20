"""state.update is serialized across processes; a failed save leaves no temp file."""
import json
import multiprocessing
import os
import unittest

from opsctl import state
from tests.fakes import tmpdir

N = 40


def _writer(state_dir, key):
    for i in range(N):
        state.update(state_dir, **{key: i})


class StateTest(unittest.TestCase):
    def test_concurrent_updates_keep_every_key(self):
        t = tmpdir()
        self.addCleanup(t.cleanup)
        d = t.name
        keys = ["k%d" % i for i in range(6)]
        ps = [multiprocessing.Process(target=_writer, args=(d, k)) for k in keys]
        for p in ps:
            p.start()
        for p in ps:
            p.join()
        self.assertEqual(state.load(d), {k: N - 1 for k in keys})

    def test_failed_save_leaves_no_temp_file_and_old_state(self):
        t = tmpdir()
        self.addCleanup(t.cleanup)
        d = t.name
        state.save(d, {"a": 1})
        with self.assertRaises(TypeError):
            state.save(d, {"x": object()})
        self.assertEqual([f for f in os.listdir(d) if f.startswith(".state-")], [])
        with open(os.path.join(d, "state.json")) as f:
            self.assertEqual(json.load(f), {"a": 1})


if __name__ == "__main__":
    unittest.main()
