# SPDX-License-Identifier: MIT
"""@package t_port
@brief DDR controller ports and the L2 cache mode: which settings let the
internal DMA reach the DDR?
"""

import os
import time

import cdma
from myr import Chip
from shaves import Shaves

chip = Chip(6000000, "monitord")
DDRC = 0x20E80000
print(
    "ports",
    [(hex(0x490 + n * 0xB0), "%08x" % chip.peek(DDRC + 0x490 + n * 0xB0)) for n in range(6)],
    "PSTAT %08x PCCFG %08x" % (chip.peek(DDRC + 0x3FC), chip.peek(DDRC + 0x400)),
)
for off in (0x4000, 0x1000, 0x10000):
    print(hex(off), ["%08x" % k for k in chip.read(DDRC + off, 4)])
print(
    "per port cfg", [["%08x" % k for k in chip.read(DDRC + 0x404 + n * 0xB0, 3)] for n in range(5)]
)
DDR, CMX, ORDER = 0x80000000, 0x70010000, 0x70018000


def test(name, pre):
    """@brief Boot, run @p pre, copy 64 bytes DDR -> CMX and print the result."""
    chip.boot("monitord")
    chip.clock(600)
    Shaves(chip)
    chip.script(pre + cdma.init())
    d = os.urandom(64)
    chip.send(DDR, d)
    chip.send(CMX, bytes(64))
    chip.write(ORDER, cdma.order(DDR, CMX, 64))
    chip.script(cdma.start(1, ORDER))
    time.sleep(0.02)
    status = chip.peek(0x78802108)
    print(name, chip.fetch(CMX, 64) == d, "int %08x" % status, flush=True)


L2 = 0x20FD0000
test("as is", [])
test("cache mode 14", [("w", L2, 14)])
test("cache mode 22", [("w", L2, 22)])
test("mode 7", [("w", L2, 7)])
test("ports on", [("w", DDRC + 0x490 + n * 0xB0, 1) for n in range(5)])
