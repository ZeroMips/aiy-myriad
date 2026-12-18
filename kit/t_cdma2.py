# SPDX-License-Identifier: MIT
"""@package t_cdma2
@brief Internal DMA: which configuration bits and address aliases work?
Each case boots the chip fresh and copies 64 bytes.
"""

import os
import time

import cdma
from myr import Chip
from shaves import Shaves

DDR, CMX, ORDER = 0x80000000, 0x70010000, 0x70018000
C = cdma.BASE
chip = None


def go(name, src, dst, change_cfg=lambda x: x, pre=(), n=64, change_order=None):
    """@brief Boot, copy @p n bytes from @p src to @p dst and print what happened.

    @param name         printed name of the case
    @param src          source address
    @param dst          destination address
    @param n            bytes to copy
    @param change_cfg   changes the configuration word of the order
    @param pre          commands before the DMA set-up
    @param change_order changes the whole order
    """
    global chip
    if chip is None:
        chip = Chip(6000000, "monitord")
    else:
        chip.boot("monitord")
    chip.clock(600)
    Shaves(chip)
    chip.script(list(pre) + cdma.init())
    data = os.urandom(n)
    chip.send(src, data)
    chip.send(dst, bytes(n))
    order = cdma.order(src, dst, n)
    order[1] = change_cfg(order[1])
    if change_order:
        order = change_order(order)
    chip.write(ORDER, order)
    cmds = [
        ("w", C + 0x110, 1 << 14),
        ("w", C + 0xF0 + 8, 0),
        ("w", C + 0x30, 4),
        ("w", C + 0x168, 0),
        ("d", C + 0x128, ORDER),
    ]
    chip.script(cmds)
    time.sleep(0.05)
    regs = [chip.peek(C + k) for k in (0x108, 0x38, 0x150, 0x154, 0x128, 0x12C)]
    print(
        "%-28s copied %s | int %08x stat %08x dbg %08x %08x link %08x %08x"
        % ((name, chip.fetch(dst, n) == data) + tuple(regs)),
        flush=True,
    )


def addresses(f):
    """@brief Order changer that applies @p f to source and destination."""
    return lambda w: [w[0], w[1], f(w[2]), f(w[3])] + w[4:]


def upper_alias(x):
    """@brief DDR address -> its alias at 0xC0000000."""
    return x | 0x40000000 if x >> 28 == 8 else x


go("CMX->DDR", CMX, DDR)
go("DDR->CMX 1D", DDR, CMX, lambda x: x & ~3)
go("burst 0", DDR, CMX, lambda x: x & ~0xF0)
go("burst 7", DDR, CMX, lambda x: x & ~0x80)
go("small cfg", DDR, CMX, lambda x: x & 0x1F0F5)
go("alias C0000000", DDR, CMX, change_order=addresses(upper_alias))
go("prio bits 0", DDR, CMX, lambda x: x & ~0xC)
go("prio bits 3", DDR, CMX, lambda x: x | 0xC)
go("DDR +16 MB", DDR + 0x1000000, CMX)
go("high 07ef", DDR, CMX, lambda x: x | 0x07EF0000)
print(
    "clocks",
    ["%08x" % chip.peek(0x10F00000 + k) for k in (0, 4, 0x10, 0x14, 0xF0, 0xF4)],
    "cmx",
    ["%08x" % chip.peek(0x20FC0000 + k) for k in (0x48, 0x4C, 0x50)],
)
