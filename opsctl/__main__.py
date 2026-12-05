import os
import sys

from opsctl import instance
from opsctl.cli import main

try:
    instance.apply(os.environ)
except ValueError as e:
    sys.exit("opsctl: %s" % e)
sys.exit(main(sys.argv[1:]))
