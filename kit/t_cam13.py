# SPDX-License-Identifier: MIT
"""@package t_cam13
@brief Camera, step 13: is the output path (LCD -> MIPI TX 3) running? Which
LCD and MIPI registers change over 0.2 s, with and without the sensor.
"""

import subprocess
import time

import camera
from myr import Chip

BUF = 0x83000000
chip = Chip(6000000, "monitord")
camera.start(chip, BUF)
camera.start_output(chip, BUF)
AREAS = [
    (0x30FC0000, 0x500),
    (0x30FC2000, 0x60),
    (camera.MIPI + 0x200, 0x80),
    (camera.MIPI + 0x600, 0x100),
    (camera.MIPI + 0x100, 0x100),
    (0x30C10000, 0x60),
]


def snap():
    """@brief All registers of AREAS: {address: value}."""
    return {a + 4 * i: v for a, n in AREAS for i, v in enumerate(chip.read(a, n // 4))}


def changes(label):
    """@brief Print the registers that change within 0.2 s; returns the second snapshot."""
    before = snap()
    time.sleep(0.2)
    after = snap()
    print(
        label + ":",
        " ".join(
            "%08x:%x->%x" % (k, before[k], after[k])
            for k in sorted(before)
            if before[k] != after[k]
        )
        or "nothing",
        flush=True,
    )
    return after


s = changes("without sensor")
print(
    "LCD non-zero:",
    " ".join(
        "%03x:%x" % (k - 0x30FC0000, v)
        for k, v in sorted(s.items())
        if 0x30FC0000 <= k < 0x30FC0500 and v
    ),
)
print(
    "MIPI 0x100..: ",
    " ".join(
        "%03x:%x" % (k - camera.MIPI, v)
        for k, v in sorted(s.items())
        if camera.MIPI + 0x100 <= k < camera.MIPI + 0x200 and v
    ),
)
cam = subprocess.Popen(
    ["raspistill", "-n", "-t", "0"],
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)
time.sleep(2)
changes("with sensor")
cam.kill()
cam.wait()
print(
    subprocess.run(
        ["vcdbg", "log", "msg"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    ).stdout.decode(errors="replace")[-1500:]
)
