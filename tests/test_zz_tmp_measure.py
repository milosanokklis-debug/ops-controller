import os, sys, unittest
from tests import test_orchestrator_guard as g


class Measure(g.GuardCase):
    def test_measure(self):
        refs = sorted(g.reference_cpu() for _ in range(10))
        print("\nMEASURE reference", [round(v, 3) for v in refs], "cores", os.cpu_count(), file=sys.stderr)
        for unit in ('\\"&eval &', "x=1 a! ", "2>&1 "):
            _, cpu = g.child_cpu(lambda: self.guard(g.bash(unit * 30000 + "echo hi", "orchestrator")))
            print("MEASURE guard", repr(unit), round(cpu, 3), file=sys.stderr)
        os.system("lscpu | grep 'Model name' >&2")
