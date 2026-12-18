# SPDX-License-Identifier: MIT
"""@package t_cam10
@brief Camera, step 10: which reset pulses still let the first start work,
at the default clock and at 600 MHz with the SHAVEs set up. Result: the
media subsystem (MSS) reset after the clock set-up stops the CIF for good;
camera.start() now sets the clocks up again after its reset pulses.
"""

import subprocess
import time

import camera
from myr import Chip
from shaves import Shaves

for mhz in (0, 600):
    for resets in ((), ("mipi",), ("mss",), ("mipi", "mss")):
        chip = Chip(6000000, "monitord")
        if mhz:
            chip.clock(mhz)
            Shaves(chip)
        camera.start(chip, 0x83000000)
        pulses = []
        if "mipi" in resets:
            pulses += [("w", 0x30C10040, 0xFFFFFFFF & ~(0x7F << 18)), ("w", 0x30C10040, 0xFFFFFFFF)]
        if "mss" in resets:
            pulses += [("w", 0x30F10040, 0), ("w", 0x30F10040, 0xFFFFFFFF)]
        if pulses:
            chip.script(pulses)
            camera.start(chip, 0x83000000)
        cam = subprocess.Popen(
            ["raspistill", "-n", "-t", "0"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(1.5)
        a = camera.lines_seen(chip)
        time.sleep(2)
        n = camera.lines_seen(chip) - a
        cam.terminate()
        cam.wait()
        print(
            "clock %3s, resets %-15s: %3d frames in 2 s"
            % (mhz or "-", "+".join(resets) or "none", n),
            flush=True,
        )
        time.sleep(1)
