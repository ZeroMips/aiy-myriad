# SPDX-License-Identifier: MIT
"""@package spitest
@brief SPI link test: random patterns of growing size at growing speed, errors counted."""

import random
import time

import myrlab as lab
from myr import Chip, ChipError

chip = Chip(1000000)
print("SPI version %08x" % chip.peek(0x20E4005C))
rng = random.Random(7)
ADDR = 0x701C0000
for hz in (1000000, 2000000, 4000000, 6000000, 8000000, 10000000, 13800000):
    lab.spi.max_speed_hz = hz
    results = []
    for n in (1, 16, 256, 4096, 8192):
        bad = 0
        last = ""
        t_write = t_read = 0
        N = 5
        for _ in range(N):
            data = [rng.getrandbits(32) for _ in range(n)]
            try:
                t = time.time()
                chip.write(ADDR, data)
                t2 = time.time()
                got = chip.read(ADDR, n)
                t_read += time.time() - t2
                t_write += t2 - t
                bad += got != data
            except ChipError as e:
                bad += 1
                last = str(e)[:110]
                chip.hz = 1000000
                chip.boot()
                lab.spi.max_speed_hz = hz
        if not bad and n >= 4096:
            extra = " w %.0f r %.0f kB/s" % (4 * n * N / t_write / 1e3, 4 * n * N / t_read / 1e3)
        else:
            extra = " [%s]" % last if last else ""
        results.append("%d words %d/%d ok" % (n, N - bad, N) + extra)
    print("%.1f MHz: " % (hz / 1e6) + " | ".join(results), flush=True)
