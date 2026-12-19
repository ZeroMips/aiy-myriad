# SPDX-License-Identifier: MIT
"""@package t_mact4
@brief Cycles of the convolution's multiply-accumulate blocks on SHAVE 1
(shave/src/mact4.c): MAC_LOOP (assembly loop over pairs of planes), MAC_PAIR (2
planes, 4 places), MAC_ONE (1 plane) and an empty loop, timed by the Pi with two round counts (the difference cancels
the start-up).

Usage: t_mact4.py [ROUNDS]
"""

import sys
import time

from myr import Chip
from shaves import Shaves, unpack

rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 200000
chip = Chip(6000000)
print("clock", chip.clock(600))
shaves = Shaves(chip, 2)
shaves.load(1, *unpack("mact4.prog")[1])
d = shaves.data(1)
chip.send(d + 256, bytes(16 * 640))  # zero inputs and weights


def timed(mode, n, pairs=0):
    chip.write(d, [mode, n, pairs])
    t = time.time()
    shaves.run({1: d}, loops=400000000, timeout=60)
    return time.time() - t


for pairs in (1, 4, 16):
    t1, t2 = timed(3, rounds // pairs, pairs), timed(3, 3 * (rounds // pairs), pairs)
    cycles = (t2 - t1) / (2 * (rounds // pairs)) * 600e6
    print(
        "MAC_LOOP(%2d) %7.1f cycles, %.2f per vector MAC" % (pairs, cycles, cycles / (64 * pairs))
    )
for mode, name, macs in ((0, "MAC_PAIR", 64), (1, "MAC_ONE", 32), (2, "empty", 0)):
    t1, t2 = timed(mode, rounds), timed(mode, 3 * rounds)
    cycles = (t2 - t1) / (2 * rounds) * 600e6
    print(
        "%-8s %6.1f cycles per round%s"
        % (name, cycles, (", %.2f per vector MAC" % (cycles / macs)) if macs else "")
    )
