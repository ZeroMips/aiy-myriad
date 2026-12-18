# SPDX-License-Identifier: MIT
"""@package mkprog
@brief Builds a SHAVE program for several slices -> build/NAME.prog.

Usage: mkprog.py NAME ENTRY [slices] [-O..] [compiler options..]

The .prog file is a pickle (protocol 3, readable on the kit): a list with
(entry, image) for each slice 0..slices-1.
"""

import pickle
import sys

from shv import ROOT, build, link

name, entry = sys.argv[1:3]
slices = int(sys.argv[3]) if len(sys.argv) > 3 else 1
progs = [build(name, entry, 0, *(sys.argv[4:5]), cflags=sys.argv[5:])]
progs += [link(name, entry, i, quiet=True) for i in range(1, slices)]
pickle.dump(progs, open(ROOT + "/build/%s.prog" % name, "wb"), protocol=3)
print(
    name, "linked for", slices, "slices; identical code:", all(p[1] == progs[0][1] for p in progs)
)
