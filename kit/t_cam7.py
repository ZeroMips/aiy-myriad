# SPDX-License-Identifier: MIT
"""@package t_cam7
@brief Camera, step 7: how CIF0's status (+0x04), line counter (+0x20) and
+0x28 behave over time, to find the end-of-frame bit. Without and with the
interrupt enable Google writes (+0x08 = 4).
"""

import subprocess
import time

import camera
from myr import Chip

CIF = camera.CIF
BUF = 0x83000000
chip = Chip(6000000, "monitord")
camera.start(chip, BUF)
cam = subprocess.Popen(
    ["raspistill", "-n", "-t", "0"],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
time.sleep(2)
try:
    for enable in (0, 4):
        chip.poke(CIF + 0x8, enable)
        chip.script(
            [
                ("w", CIF + 0xC, 0xFFFFF),
                ("w", CIF + 0xE0, 0x600),
                ("w", CIF + 0xDC, 1),
                ("w", CIF + 0xE4, BUF),
                ("w", CIF + 0xF0, BUF),
                ("w", CIF + 0xE0, 0x601),
            ]
        )
        t0 = time.time()
        rows = []
        while time.time() - t0 < 0.25:
            rows.append(
                (
                    time.time() - t0,
                    *chip.script(
                        [
                            ("r", CIF + 4),
                            ("r", CIF + 0x20),
                            ("r", CIF + 0x28),
                            ("r", CIF + 0xE0),
                            ("r", CIF + 0x108),
                        ]
                    ),
                )
            )
        print("+0x08 = %d: %d samples" % (enable, len(rows)))
        last = None
        for r in rows:
            key = (r[1], r[4])
            if key != last:
                print(
                    "  %6.1f ms  status %08x lines %4d  28 %08x  e0 %03x  108 %08x"
                    % (r[0] * 1e3, r[1], r[2], r[3], r[4], r[5])
                )
                last = key
finally:
    cam.kill()
    cam.wait()
