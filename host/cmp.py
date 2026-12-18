# SPDX-License-Identifier: MIT
"""@package cmp
@brief Compares pulse-wire recordings: one column per recording with the SHAVE
state after the start (frame 6) and the SHAVE clock and reset registers.

Usage: cmp.py RECORDING.edges..
"""

import sys

from dec import NAMES, SHV, SYS, frames, read_edges, words

columns = {}
for path in sys.argv[1:]:
    found = {tag: ws for tag, ws, ok in frames(words(read_edges(path))) if ok}
    columns[path.split("/")[-1].replace(".edges", "")] = found
print("%-9s" % "" + " ".join("%-12s" % name for name in columns))
for tag, regs in ((2, SYS[-2:]), (6, SHV)):
    for reg in regs:
        i = NAMES[tag][1].index(reg)
        print(
            "%-9s" % reg
            + " ".join(
                "%-12s" % ("%08x" % f[tag][i] if tag in f else "missing") for f in columns.values()
            )
        )
