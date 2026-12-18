# SPDX-License-Identifier: MIT
"""@package t_mem
@brief DDR test with all SHAVEs (shave/src/memtest.c): 512 MB written and
checked with three patterns, controls that must fail, and read speed.
"""

import os
import time

from myr import Chip
from shaves import Shaves, unpack

progs = unpack("memtest.prog")
N = 12
DDR = 0x80000000
TOTAL = 512 << 20
MB = 1 << 20
chip = Chip(6000000, "monitord")
print("clock %g MHz" % chip.clock(600))
shaves = Shaves(chip)
for i in range(N):
    shaves.load(i, *progs[i])


def go(mode, seed, total=TOTAL, ids=range(N)):
    """@brief Run memtest on the SHAVEs @p ids, each on its part of @p total bytes.

    @param mode  0 write, 1 check, 2 read only, 3 check the inverted pattern
    @param seed  start value of the pattern
    @param total bytes to test, from the start of the DDR
    @param ids   SHAVEs to use
    @return (wrong words, first wrong addresses, seconds)
    """
    ids = list(ids)
    k = len(ids)
    part = total // k & ~0xFFFFF
    jobs = [(i, DDR + x * part, part if x < k - 1 else total - x * part) for x, i in enumerate(ids)]
    # job: address, bytes, seed, mode, first wrong address, wrong count
    pre = [
        ("w", shaves.data(i) + 4 * q, v)
        for i, a, n in jobs
        for q, v in enumerate((a, n, seed, mode, 0xFFFFFFFF, 0))
    ]
    post = [("r", shaves.data(i) + 4 * q) for i in ids for q in (4, 5)]
    t = time.time()
    results, values = shaves.run(
        {i: shaves.data(i) for i in ids}, pre, post, loops=800000000, timeout=120
    )
    t = time.time() - t
    assert all(v == 0x600D for v in results.values()), results
    return sum(values[0::2]), [hex(x) for x, b in zip(values[1::2], values[0::2]) if b][:4], t


for seed in (0, 0xFFFFFFFF, 0x5A3C96E1):
    _, _, t1 = go(0, seed)
    bad, first, t2 = go(1, seed)
    print(
        "seed %08x: 512 MB written %.2f s (%.0f MB/s), checked %.2f s (%.0f MB/s), wrong words %d %s"
        % (seed, t1, 512 / t1, t2, 512 / t2, bad, first),
        flush=True,
    )
bad, first, _ = go(3, seed, 16 * MB)
print("control, inverted pattern over 16 MB: %d of %d words reported wrong" % (bad, 4 * MB))
chip.poke(DDR + 0x12345670, 1)
bad, first, _ = go(1, seed)
print("control, one word changed on purpose at 92345670: %d wrong, first" % bad, first)
time.sleep(20)
bad, first, _ = go(1, seed)
print("after 20 s rest: %d wrong" % bad)
for ids in ([0], range(4), range(12)):
    _, _, t = go(2, 0, TOTAL, ids)
    print("read only with %d SHAVEs: %.0f MB/s" % (len(list(ids)), 512 / t))
d = os.urandom(MB)
chip.send(DDR + 0x1000000, d)
print("1 MB Pi -> DDR -> Pi:", chip.fetch(DDR + 0x1000000, MB) == d)
