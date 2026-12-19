# SPDX-License-Identifier: MIT
"""@package t_mact3
@brief The planned convolution step with VAU.MACP (shave/src/mact3.c) on
SHAVE 1, against the accumulator model: term t goes to chain t mod 3, each
chain rounds products and sums to 16 bits (values below 2^-14 flushed to
zero), and the last instruction (MACPW) gives ((chain c+1 + chain c+2) +
chain c), c = the chain of the last term.

Usage: t_mact3.py [TRIALS]
"""

import sys

import numpy as np

from myr import Chip
from shaves import Shaves, unpack

trials = int(sys.argv[1]) if len(sys.argv) > 1 else 100
chip = Chip(6000000)
print("clock", chip.clock(600))
shaves = Shaves(chip, 2)
shaves.load(1, *unpack("mact3.prog")[1])
d = shaves.data(1)
rng = np.random.RandomState(11)


def f16(x):
    """@brief Round to 16 bits like the SHAVE: below 2^-14 to zero (sign kept)."""
    y = np.float16(x)
    return np.float16(0.0) * np.sign(y) if abs(float(y)) < 2.0**-14 else y


def add(a, b):
    return f16(np.float32(a) + np.float32(b))


def model(terms):
    """@brief The MACP chain result of a list of 16-bit terms."""
    chains = [None, None, None]
    for t, v in enumerate(terms):
        k = t % 3
        chains[k] = v if chains[k] is None else add(chains[k], v)
    c = (len(terms) - 1) % 3
    return add(add(chains[(c + 1) % 3], chains[(c + 2) % 3]), chains[c])


same = {17: 0, 9: 0}
raw = []
count = 0
for trial in range(trials):
    w = rng.uniform(-1, 1, (16, 8)).astype(np.float16)
    x = rng.uniform(-2, 2, (8, 8)).astype(np.float16)
    part = rng.uniform(-4, 4, (4, 8)).astype(np.float16)
    ones = np.ones(8, np.float16)
    chip.send(d, w.tobytes() + x.tobytes() + part.tobytes() + ones.tobytes())
    shaves.run({1: d})
    got = np.frombuffer(chip.fetch(d + 0x200, 0x80), np.float16).reshape(2, 4, 8)
    raw.append(np.concatenate([w.ravel(), x.ravel(), part.ravel(), got.ravel()]))
    for j in range(4):
        for o in range(8):
            for n, res in ((17, got[0][j][o]), (9, got[1][j][o])):
                terms = [part[j][o]]
                for q in range(n // 8):
                    for i in range(8):
                        terms.append(f16(np.float32(x[2 * j + q][i]) * np.float32(w[8 * q + i][o])))
                same[n] += res == model(terms) or (res == 0 and model(terms) == 0)
            count += 1
np.save("mact3.npy", np.array(raw))  # per trial: w 16x8, x 8x8, partials 4x8, results 2x4x8
print("values per block length:", count)
for n in (17, 9):
    print("%2d terms: %d of %d equal to the model" % (n, same[n], count))
