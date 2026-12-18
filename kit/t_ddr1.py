# SPDX-License-Identifier: MIT
"""@package t_ddr1
@brief Clock and DDR controller registers without and with the DDR start-up
program, then the first DDR accesses.
"""

import os

from myr import Chip, ChipError


def registers(chip):
    """@brief {address: value} of the clock block and the DDR controller."""
    return dict(
        (a, v)
        for base, n in ((0x10F00000, 0x60), (0x20E80000, 16))
        for a, v in zip(range(base, base + 4 * n, 4), chip.read(base, n))
    )


chip = Chip(6000000)
before = registers(chip)
chip = Chip(6000000, "monitord")
after = registers(chip)
for a in sorted(before):
    if before[a] != after[a]:
        print("%08x: %08x -> %08x" % (a, before[a], after[a]))
DDR = 0x80000000
print("before", ["%08x" % k for k in chip.read(DDR, 4)])
w = [0x11223344, 0xA5A55A5A, 0, 0xFFFFFFFF]
chip.write(DDR, w)
got = chip.read(DDR, 4)
print("DDR small write:", got == w, ["%08x" % k for k in got])
for a in (DDR, DDR + 0x1000000, DDR + 0x8000000, DDR + 0xF000000):
    d = os.urandom(65536)
    try:
        chip.send(a, d)
        print("%08x 64 kB by DMA:" % a, chip.fetch(a, 65536) == d)
    except ChipError as e:
        print("%08x" % a, e)
