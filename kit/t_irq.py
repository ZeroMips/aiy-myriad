# SPDX-License-Identifier: MIT
"""@package t_irq
@brief Internal DMA with and without its interrupts enabled: does it still
copy, and does SHAVE 0 stay halted?
"""

import os
import time

import cdma
from myr import Chip
from shaves import Shaves

chip = Chip(6000000, "monitord")
chip.clock(600)
Shaves(chip)
C = cdma.BASE
CMX, ORDER, DDR = 0x70010000, 0x701A0000, 0x80000000
for enable in (0x1E000, 0):
    chip.script(cdma.init() + [("w", C + 0x80, enable)])
    d = os.urandom(256)
    chip.send(DDR, d)
    for ch in (1, 2):
        chip.write(ORDER, cdma.order(DDR, CMX + 256 * ch, 256, ch=ch))
        chip.script(cdma.start(ch, ORDER))
        time.sleep(0.01)
        print(
            "enable %05x channel %d: copied %s, status 0x108 %08x"
            % (enable, ch, chip.fetch(CMX + 256 * ch, 256) == d, chip.peek(C + 0x108)),
            "SHAVE 0 halt %x" % chip.peek(0x20F0100C),
        )
