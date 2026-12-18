# SPDX-License-Identifier: MIT
"""@package t_clock
@brief Clock steps up to 600 MHz; at every step: the digit network
bit-exact, transfers error-free, speed measured.

Needs net.prog, w.bin, img.bin, ref.bin (see t_net.py).
"""

import os
import time

from myr import Chip, ChipError
from shaves import Shaves, unpack

progs = unpack("net.prog")
weights = open("w.bin", "rb").read()
img = open("img.bin", "rb").read(7840000)
ref = open("ref.bin", "rb").read()
N = 12  # SHAVEs
B = 8  # digits per SHAVE and run
chip = Chip(6000000)


def job(shaves, i, n, rep=1):
    """@brief Commands that write the job of SHAVE @p i: in, weights, out, scratch, count, repeats."""
    d = shaves.data(i)
    return [
        ("w", d + 4 * k, v)
        for k, v in enumerate((d + 0x400, d + 0x7000, d + 0x100, d + 0x2000, n, rep))
    ]


def check(shaves, count=960):
    """@brief Number of digits whose outputs are bit-exact to ref.bin."""
    ok = 0
    for a in range(0, count, N * B):
        for i in range(N):
            chip.send(shaves.data(i) + 0x400, img[784 * (a + i * B) : 784 * (a + i * B + B)])
        shaves.run(
            {i: shaves.data(i) for i in range(N)}, [x for i in range(N) for x in job(shaves, i, B)]
        )
        for i in range(N):
            got = chip.fetch(shaves.data(i) + 0x100, 48 * B)
            k = 48 * (a + i * B)
            ok += sum(
                got[48 * m : 48 * m + 40] == ref[k + 48 * m : k + 48 * m + 40] for m in range(B)
            )
    return ok


def timed(shaves, rep):
    """@brief Seconds for one run with @p rep repeats on all SHAVEs."""
    t = time.time()
    shaves.run(
        {i: shaves.data(i) for i in range(N)},
        [x for i in range(N) for x in job(shaves, i, B, rep)],
        loops=200000000,
        timeout=60,
    )
    return time.time() - t


for mhz in (222, 300, 396, 504, 600):
    try:
        if mhz != 222:
            chip.clock(mhz)
        shaves = Shaves(chip)
        for i in range(N):
            shaves.load(i, *progs[i])
            chip.send(shaves.data(i) + 0x7000, weights)
        ok = check(shaves)
        ms = (timed(shaves, 401) - timed(shaves, 1)) / 400 / (N * B) * 1e3
        bad = 0
        for _ in range(40):
            d = os.urandom(65536)
            chip.send(0x701C0000, d)
            bad += chip.fetch(0x701C0000, 65536) != d
        ok2 = check(shaves)
        print(
            "%3d MHz: digits bit-exact %d and %d of 960; %.4f ms per digit (x MHz = %.2f); %d bad transfers of 40"
            % (mhz, ok, ok2, ms, ms * mhz, bad),
            flush=True,
        )
    except (ChipError, AssertionError) as e:
        print("%d MHz: FAILED %s" % (mhz, e))
        break
