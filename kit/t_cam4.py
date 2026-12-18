# SPDX-License-Identifier: MIT
"""@package t_cam4
@brief Camera input, step 4: with the SIPP domain on (as in t_cam3), watch the
whole MIPI block (0x30C00000..+0x800) while the Pi's camera tries to run.
"""

import subprocess
import time

from myr import Chip

MIPI = 0x30C00000
chip = Chip(6000000)
chip.script(
    [
        ("w", 0x10F00008, 0x6001000E),
        ("w", 0x10F0000C, 0x40),
        ("w", 0x30F10044, 0xFFFFFFFF),
        ("w", 0x30F10040, 0xFFFFFFFF),
        ("w", 0x30C10044, 0xFFFFFFFF),
        ("w", 0x30C10040, 0xFFFFFFFF),
    ]
)
base = chip.read(MIPI, 512)
cam = subprocess.Popen(
    ["raspistill", "-n", "-t", "3000", "-o", "/home/pi/myr/cam4.jpg"],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
)
seen = {}
t0 = time.time()
print("raspistill started", flush=True)
while cam.poll() is None and time.time() - t0 < 10:
    v = chip.read(MIPI, 512)
    for i, (a, b) in enumerate(zip(base, v)):
        if a != b:
            seen.setdefault(4 * i, set()).add(b)
    time.sleep(0.1)
if cam.poll() is None:
    cam.kill()
    print("raspistill still running after 10 s: killed", flush=True)
cam.wait()
print("raspistill:", cam.returncode, cam.stdout.read().decode(errors="replace").strip()[-200:])
print(
    "registers that changed:",
    {hex(k): sorted("%x" % x for x in s)[:6] for k, s in sorted(seen.items())},
)
