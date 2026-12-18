# SPDX-License-Identifier: MIT
"""@package t_net
@brief The digit network (shave/src/net.c) on 12 SHAVEs: right answers,
bit-exactness against ref.bin (host/refnet.c), speed, and a control with
shuffled weights.

Usage: t_net.py [COUNT]   (needs net.prog and w.bin, img.bin, lab.bin, ref.bin)
"""

import random
import struct
import sys
import time

from myr import Chip
from shaves import Shaves, unpack, words

N = 12  # SHAVEs
B = 8  # digits per SHAVE and run
chip = Chip(6000000)
shaves = Shaves(chip)
progs = unpack("net.prog")
count = int((sys.argv + [10000])[1])
weights = open("w.bin", "rb").read()
img = open("img.bin", "rb").read()
labels = open("lab.bin", "rb").read()
ref = words(open("ref.bin", "rb").read())
t = time.time()
for i in range(N):
    shaves.load(i, *progs[i])
    chip.send(shaves.data(i) + 0x7000, weights)
print("weights loaded in %.1f s" % (time.time() - t))


def job(i, n, rep=1):
    """@brief Commands that write the job of SHAVE @p i: in, weights, out, scratch, count, repeats."""
    d = shaves.data(i)
    return [
        ("w", d + 4 * k, v)
        for k, v in enumerate((d + 0x400, d + 0x7000, d + 0x100, d + 0x2000, n, rep))
    ]


def floats(w):
    """@brief 32-bit words -> floats."""
    return struct.unpack("<%df" % len(w), struct.pack("<%dI" % len(w), *w))


def score(first, count):
    """@brief (right answers, digits bit-exact, values bit-exact) over @p count digits."""
    right = same = values = 0
    for a in range(first, first + count, N * B):
        n = {i: min(B, first + count - a - i * B) for i in range(N) if a + i * B < first + count}
        for i in n:
            chip.send(shaves.data(i) + 0x400, img[784 * (a + i * B) : 784 * (a + i * B + n[i])])
        shaves.run({i: shaves.data(i) for i in n}, [x for i in n for x in job(i, n[i])])
        for i in n:
            out = words(chip.fetch(shaves.data(i) + 0x100, 48 * n[i]))
            for m in range(n[i]):
                got = out[12 * m : 12 * m + 10]
                k = a + i * B + m
                f = floats(got)
                right += f.index(max(f)) == labels[k]
                want = ref[12 * k : 12 * k + 10]
                q = sum(x == y for x, y in zip(got, want))
                values += q
                same += q == 10
    return right, same, values


t = time.time()
r = score(0, count)
print(
    "SHAVEs: %d of %d digits right; outputs bit-exact to reference: %d of %d digits, %d of %d values; "
    "%.0f s with transfers" % (r[0], count, r[1], count, r[2], 10 * count, time.time() - t),
    flush=True,
)


def timed(ids, rep):
    t = time.time()
    shaves.run(
        {i: shaves.data(i) for i in ids},
        [x for i in ids for x in job(i, B, rep)],
        loops=60000000,
        timeout=60,
    )
    return time.time() - t


all12 = (timed(range(N), 401) - timed(range(N), 1)) / 400 / (N * B)
one = (timed([0], 401) - timed([0], 1)) / 400 / B
print(
    "pure calculation: 1 SHAVE %.4f ms per digit, 12 SHAVEs %.4f ms per digit (%.0f digits/s), ratio %.1f"
    % (one * 1e3, all12 * 1e3, 1 / all12, one / all12)
)
random.seed(1)
shuffled = words(weights)
random.shuffle(shuffled)
shuffled = struct.pack("<%dI" % len(shuffled), *shuffled)
for i in range(N):
    chip.send(shaves.data(i) + 0x7000, shuffled)
r = score(0, 960)
print("control with shuffled weights: %d of 960 right, %d bit-exact" % (r[0], r[1]))
