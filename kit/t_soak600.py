# SPDX-License-Identifier: MIT
"""@package t_soak600
@brief One minute of 64 KiB transfers through the DDR at 600 MHz and the fast SPI speeds."""

import os
import time

from myr import Chip, ChipError

chip = Chip(6000000, "monitord")
chip.clock(600)
bad = n = 0
t = time.time()
while time.time() - t < 60:
    d = os.urandom(65536)
    n += 1
    try:
        chip.send(0x80000000 + 65536 * (n % 8000), d)
        bad += chip.fetch(0x80000000 + 65536 * (n % 8000), 65536) != d
    except ChipError as e:
        bad += 1
        print(e)
print(
    "600 MHz, %.0f/%.0f MHz SPI, through DDR: %d blocks, %.0f MB, %d bad"
    % (chip.send_hz / 1e6, chip.fetch_hz / 1e6, n, n * 0.131072, bad)
)
