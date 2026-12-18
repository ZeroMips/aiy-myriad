# SPDX-License-Identifier: MIT
"""@package t_cpr
@brief Reads the clock block (CPR) as our programs find it (read only)."""

from myr import Chip

chip = Chip(6000000)
CPR = 0x10F00000
values = chip.read(CPR, 0x60)
for i in range(0, 0x60, 8):
    print("%08x: " % (CPR + 4 * i) + " ".join("%08x" % k for k in values[i : i + 8]))
