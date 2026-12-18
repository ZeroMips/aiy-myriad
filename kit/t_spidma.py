# SPDX-License-Identifier: MIT
"""@package t_spidma
@brief Bulk transfers: each direction at rising SPI speed, the other one at a safe speed.

Usage: t_spidma.py [MHZ]  (system clock; default as after boot)
"""

import os
import sys
import time

from myr import Chip, ChipError

chip = Chip(6000000)
if len(sys.argv) > 1:
    chip.clock(int(sys.argv[1]))
ADDR = 0x701C0000
SAFE = 6000000


def test(hz, sending):
    """@brief Transfers of several sizes, 10 each, with the tested direction at @p hz."""
    results = []
    if sending:
        chip.fetch_hz, chip.send_hz = SAFE, hz
    else:
        chip.fetch_hz, chip.send_hz = hz, SAFE
    for n in (4, 60, 1024, 4092, 4096, 16384, 65536):
        ok = 0
        t = 0
        N = 10
        last = ""
        for _ in range(N):
            d = os.urandom(n)
            try:
                t0 = time.time()
                chip.send(ADDR, d)
                t1 = time.time()
                got = chip.fetch(ADDR, n)
                t2 = time.time()
                t += t1 - t0 if sending else t2 - t1
                ok += got == d
            except ChipError as e:
                last = str(e)[:60]
                t = 1e9
                if "ready" in last:
                    chip.boot()
                    if len(sys.argv) > 1:
                        chip.clock(int(sys.argv[1]))
        results.append(
            "%d: %d" % (n, ok)
            + (" (%.0f kB/s)" % (n * N / t / 1e3) if n >= 16384 and t < 1e8 else "")
            + (" [%s]" % last if last else "")
        )
    print(
        "%s %.1f MHz, good of 10: " % ("send " if sending else "fetch", hz / 1e6)
        + " | ".join(results),
        flush=True,
    )


for hz in (10000000, 16000000, 21000000, 25000000, 32000000, 42000000, 50000000):
    test(hz, True)
for hz in (10000000, 12500000, 16000000, 21000000, 25000000, 32000000):
    test(hz, False)
