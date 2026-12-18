# SPDX-License-Identifier: MIT
"""@package t_soak
@brief 90 seconds of 64 KiB transfers to CMX and back at the default speeds."""

import os
import time

from myr import Chip, ChipError

chip = Chip(6000000)
bad = n = 0
t = time.time()
while time.time() - t < 90:
    d = os.urandom(65536)
    n += 1
    try:
        chip.send(0x701C0000, d)
        bad += chip.fetch(0x701C0000, 65536) != d
    except ChipError as e:
        bad += 1
        print(e)
        chip.boot()
print(
    "soak at defaults (%.1f/%.1f MHz): %d blocks of 64 kB each way, %.1f MB in total, %d bad"
    % (chip.send_hz / 1e6, chip.fetch_hz / 1e6, n, n * 0.131072, bad)
)
