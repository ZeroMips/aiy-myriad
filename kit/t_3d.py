# SPDX-License-Identifier: MIT
"""@package t_3d
@brief Internal DMA with planes (3D): what do the plane count field and the
length mean? Copies 3 lines of 16 bytes from each of several planes.
"""

import os
import time

import cdma
from myr import Chip
from shaves import Shaves

chip = Chip(6000000, "monitord")
chip.clock(600)
Shaves(chip)
chip.script(cdma.init())
DDR, CMX, ORDER = 0x80000000, 0x70010000, 0x701A0000
src = os.urandom(4096)
chip.send(DDR, src)
for name, length in (("len per plane", 3 * 16), ("len all planes", 3 * 16 * 4)):
    for planes_field in (3, 4):
        chip.send(CMX, bytes(4096))
        # 16-byte lines, source stride 64, destination stride 32, planes 512 / 256 apart
        chip.write(
            ORDER,
            [0, 0xF80000F5 | 14 << 12, DDR, CMX, length, planes_field, 16, 64, 16, 32, 512, 256],
        )
        chip.script(cdma.start(1, ORDER))
        time.sleep(0.01)
        out = chip.fetch(CMX, 4096)
        lines_ok = [
            (p, y)
            for p in range(5)
            for y in range(3)
            if out[p * 256 + y * 32 : p * 256 + y * 32 + 16]
            == src[p * 512 + y * 64 : p * 512 + y * 64 + 16]
        ]
        print(
            name,
            "field",
            planes_field,
            "int %08x" % chip.peek(0x78802108),
            "lines ok",
            lines_ok,
            "nonzero bytes",
            sum(x != 0 for x in out),
        )
