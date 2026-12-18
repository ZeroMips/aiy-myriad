# SPDX-License-Identifier: MIT
"""@package t_cam5
@brief Camera input, step 5: Google's MIPI receiver set-up (from Google's
DrvMipiInit, run in host/lemu.py) for controller 0, 2 lanes, RAW10, then
watch the MIPI block while the Pi's camera runs.

Usage: t_cam5.py [912|373]   (lane rate in Mbit/s; Google picks one of the two)
"""

import subprocess
import sys
import time

from myr import Chip

MIPI = 0x30C00000
HSFREQ = {912: 0x14, 373: 0x4A}
rate = int(sys.argv[1]) if len(sys.argv) > 1 else 912

SIPP_ON = [
    ("w", 0x10F00008, 0x6001000E),
    ("w", 0x10F0000C, 0x40),
    ("w", 0x30F10044, 0xFFFFFFFF),
    ("w", 0x30F10040, 0xFFFFFFFF),
    ("w", 0x30C10044, 0xFFFFFFFF),
    ("w", 0x30C10040, 0xFFFFFFFF),
]
# aux clocks as Google sets them: config 0x10F00070 + 4 * bit = source << 28 | num << 16 | den,
# MEDIA (bit 19) source 6 at 1/1, MIPI_ECFG and MIPI_CFG (bits 22, 23) source 6 at 1/12
AUX_ON = [
    ("w", 0x10F000BC, 0x60010001),
    ("w", 0x10F000C8, 0x6001000C),
    ("w", 0x10F000CC, 0x6001000C),
]
# D-PHY 0 through its test interface (+0x230 clear, +0x234 clock, +0x238 enable, +0x240 data)
RX0 = [
    ("w", MIPI + 0x230, 1),
    ("w", MIPI + 0x230, 0),
    ("w", MIPI + 0x234, 1),
    ("w", MIPI + 0x238, 1),
    ("w", MIPI + 0x240, 0),
    ("w", MIPI + 0x238, 0),
    ("w", MIPI + 0x234, 0),
    ("w", MIPI + 0x200, 0x00000001),
    ("w", MIPI + 0x200, 0x00010001),
    ("w", MIPI + 0x200, 0x01010101),
    ("w", MIPI + 0x234, 1),
    ("w", MIPI + 0x238, 1),
    ("w", MIPI + 0x240, 0x44),
    ("w", MIPI + 0x238, 0),
    ("w", MIPI + 0x234, 0),
    ("w", MIPI + 0x240, HSFREQ[rate]),
    ("w", MIPI + 0x238, 1),
    ("w", MIPI + 0x238, 0),
    ("w", MIPI + 0x300, 0x0F3F0015),
    ("w", MIPI + 0x334, 8),
    ("w", MIPI + 0x3A0, 0x800),
]

chip = Chip(6000000)
chip.script(SIPP_ON)
chip.script(AUX_ON)
chip.poke(0x10F000F0, chip.peek(0x10F000F0) | 0xC80000)
before = chip.read(MIPI, 512)
chip.script(RX0)
base = chip.read(MIPI, 512)
print(
    "set-up changed:",
    ["%03x:%08x->%08x" % (4 * i, a, b) for i, (a, b) in enumerate(zip(before, base)) if a != b],
    flush=True,
)
cam = subprocess.Popen(
    ["raspistill", "-n", "-t", "3000", "-o", "/home/pi/myr/cam5.jpg"],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
)
print("raspistill started", flush=True)
seen = {}
t0 = time.time()
while cam.poll() is None and time.time() - t0 < 10:
    v = chip.read(MIPI, 512)
    for i, (a, b) in enumerate(zip(base, v)):
        if a != b:
            seen.setdefault(4 * i, []).append(b)
    time.sleep(0.05)
if cam.poll() is None:
    cam.kill()
    print("raspistill still running after 10 s: killed", flush=True)
cam.wait()
print("raspistill:", cam.returncode, cam.stdout.read().decode(errors="replace").strip()[-200:])
for k, vals in sorted(seen.items()):
    print("  %03x: %d changes, values %s" % (k, len(vals), sorted({"%x" % x for x in vals})[:8]))
