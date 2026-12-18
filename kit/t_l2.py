# SPDX-License-Identifier: MIT
"""@package t_l2
@brief Register dump: CMX control, L2 cache, MSS and internal DMA blocks."""

from myr import Chip
from shaves import Shaves

chip = Chip(6000000, "monitord")
Shaves(chip)
for base, n in (
    (0x20FC1000, 32),
    (0x20FC1C00, 16),
    (0x20FD0000, 32),
    (0x20EF0000, 20),
    (0x30F10000, 24),
    (0x78802000, 0x5C),
):
    for i in range(0, n, 8):
        print(
            "%08x: " % (base + 4 * i)
            + " ".join("%08x" % k for k in chip.read(base + 4 * i, min(8, n - i)))
        )
