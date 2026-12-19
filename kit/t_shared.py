# SPDX-License-Identifier: MIT
"""@package t_shared
@brief Can the SHAVEs share one copy of the weights in another CMX slice?
Runs the multiply-accumulate loop (shave/src/mact4.c, MAC_LOOP of 16 pairs of
planes) with the weights in the SHAVE's own slice or in SHAVE 0's data area,
on one SHAVE, on 2-4 SHAVEs or on SHAVEs 1-11 at once; checks the results against the run
with local weights and prints the cycles per pair.

Usage: t_shared.py [ROUNDS]
"""

import struct
import sys
import time

import numpy as np

from myr import Chip
from shaves import Shaves, unpack

rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
PAIRS = 16
chip = Chip(6000000)
print("clock", chip.clock(600))
shaves = Shaves(chip)
progs = unpack("mact4.prog")
ALL = list(range(1, 12))
for i in ALL:
    shaves.load(i, *progs[i])
rng = np.random.RandomState(1)
inputs = rng.uniform(-1, 1, 8 * 2 * PAIRS * 16 + 8 * 64).astype(np.float16).tobytes()
weights = rng.uniform(-0.1, 0.1, 8 * 16 * (PAIRS + 1)).astype(np.float16).tobytes()
SHARED = Shaves.data(0) + 0x1000
OWN = 256 + 16 * 512  # weights after the inputs
chip.send(SHARED, weights)
for i in ALL:
    d = Shaves.data(i)
    chip.send(d + 256, inputs[: 16 * 512])
    chip.send(d + OWN, weights)


def run(who, shared, n):
    """@brief MAC_LOOP rounds on SHAVEs @p who; returns (seconds, {shave: result bytes})."""
    for i in who:
        chip.write(Shaves.data(i), [3, n, PAIRS, SHARED if shared else Shaves.data(i) + OWN])
    t = time.time()
    shaves.run({i: Shaves.data(i) for i in who}, loops=400000000, timeout=60)
    t = time.time() - t
    return t, {i: chip.fetch(Shaves.data(i) + 32, 64) for i in who}


_, ref = run([1], False, 1)
for who, name, modes in (
    ([1], "SHAVE 1", (False, True)),
    (ALL, "SHAVEs 1-11", (False, True)),
    ([1, 2], "SHAVEs 1-2", (True,)),
    ([1, 2, 3], "SHAVEs 1-3", (True,)),
    ([1, 2, 3, 4], "SHAVEs 1-4", (True,)),
):
    for shared in modes:
        t1, r1 = run(who, shared, rounds)
        t2, r2 = run(who, shared, 3 * rounds)
        _, r = run(who, shared, 1)
        ok = all(v == ref[1] for v in r.values())
        cyc = (t2 - t1) / (2 * rounds) * 600e6 / PAIRS
        print(
            "%-12s weights %-7s %6.1f cycles per pair, results %s"
            % (name, "shared" if shared else "own", cyc, "same" if ok else "DIFFERENT")
        )
print("result words", struct.unpack("<4H", ref[1][:8]))
