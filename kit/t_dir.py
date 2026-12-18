# SPDX-License-Identifier: MIT
"""@package t_dir
@brief Which way to the DDR works for the internal DMA? Tries bus
arbitration settings and the MSS clocks; the result is read by the LEON,
independent of the SHAVEs.
"""

import os
import time

import cdma
from myr import Chip
from shaves import Shaves

chip = Chip(6000000, "monitord")
CMX, ORDER, DDR = 0x70010000, 0x70018000, 0x80000000


def go(name, src, dst, init=True, clk=600, pre=()):
    """@brief Boot, set up, copy 64 bytes and print the registers and the destination."""
    chip.boot("monitord")
    if clk:
        chip.clock(clk)
    Shaves(chip)
    chip.script(list(pre) + cdma.init())
    d = os.urandom(64)
    if init:
        chip.send(src, d)
        chip.send(dst, bytes(64))
    chip.write(ORDER, cdma.order(src, dst, 64))
    chip.script(cdma.start(1, ORDER))
    time.sleep(0.02)
    print(
        "%-34s int %08x stat %08x | dst %s"
        % (
            name,
            chip.peek(0x78802108),
            chip.peek(0x78802038),
            ["%08x" % k for k in chip.read(dst, 2)],
        ),
        "src %s" % d[:8][::-1].hex(),
        flush=True,
    )


def show(name, addr, n=1):
    print(name, ["%08x" % v for v in chip.read(addr, n)], flush=True)


ARBITRATION = [("w", 0x20FC0080 + 4 * i, 0x13131313) for i in range(16)]
go("arbitration", DDR, CMX, pre=ARBITRATION)
show("  20fc0080", 0x20FC0080, 4)
MSS_CLOCKS = [("w", 0x30F1003C, 0xFFFFFFFF), ("w", 0x30F10040, 0xFFFFFFFF)]
go("MSS clocks all", DDR, CMX, pre=MSS_CLOCKS)
show("  30f1003c", 0x30F1003C, 4)
go("both", DDR, CMX, pre=ARBITRATION + MSS_CLOCKS)
go("both, CMX->DDR", CMX, DDR, pre=ARBITRATION + MSS_CLOCKS)
