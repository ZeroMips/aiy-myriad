# SPDX-License-Identifier: MIT
"""@package t_sq
@brief 12 SHAVEs at once with a small integer function (shave/src/sq.c):
right results per SHAVE over 30 rounds, and the time of one round.
"""

import random
import time

from myr import Chip
from shaves import Shaves, unpack


def expected(n):
    return (sum(i * i for i in range(1, n + 1)) & 0xFFFFFFFF) ^ 0x5A5A


chip = Chip(6000000)
shaves = Shaves(chip)
progs = unpack("sq.prog")
for i in range(12):
    shaves.load(i, *progs[i])
bad = {}
rng = random.Random(5)
for k in range(30):
    args = {i: rng.randrange(0, 400) for i in range(12)}
    out, _ = shaves.run(args)
    for i in args:
        bad[i] = bad.get(i, 0) + (out[i] != expected(args[i]))
print("12 SHAVEs at once, 30 rounds, wrong results per SHAVE:", bad)
t = time.time()
for _ in range(50):
    shaves.run(args)
print("%.1f ms per round of 12 starts" % ((time.time() - t) * 20))
