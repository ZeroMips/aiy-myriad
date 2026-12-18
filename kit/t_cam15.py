# SPDX-License-Identifier: MIT
"""@package t_cam15
@brief What happens at a sensor mode switch? raspistill runs in mode 4 (1640 x 1232)
with the monitor serving the camera and takes full-size photos (3280 x 2464) every few
seconds; meanwhile the receiver's last packet header, the CIF's frame counter and line
and the monitor's frame count, mode and switches are logged whenever the header changes,
and once a second.

Usage: t_cam15.py [SECONDS] [-- RASPISTILL OPTIONS]
"""

import glob
import os
import sys
import time

import camera
from myr import Chip

args = sys.argv[1:]
extra = args[args.index("--") + 1 :] if "--" in args else []
args = args[: args.index("--")] if "--" in args else args
seconds = float(args[0]) if args else 14
for f in glob.glob("full_*.jpg"):
    os.remove(f)
chip = Chip(6000000, "monitord")
chip.clock(600)
BUFS = (0x83000000, 0x83400000, 0x83800000)
options = ["-tl", "5000", "-w", "3280", "-h", "2464", "-o", "full_%02d.jpg"] + extra
## marker words in the full-size buffers: start, middle, end; still there = never written
MARK = 0x5A5AA5A5
size = 3280 * 2 * 2466
marks = [b + off for b in camera.FULL_BUFS for off in (0, size // 2 & ~3, size - 4)]
chip.script([("w", a, MARK) for a in marks])
sensor = camera.Sensor(chip, BUFS, options)
print("camera running", flush=True)


def header_text(h):
    """@brief A CSI-2 packet header: data type and word count."""
    return "type %02x, %d bytes" % (h >> 24, (h >> 8) & 0xFFFF)


try:
    t0 = time.time()
    last, tick = None, 0
    while time.time() - t0 < seconds:
        h, frames, line, served, mode, switches = chip.script(
            [
                ("r", camera.MIPI + 0x338),
                ("r", camera.CIF + 0x20),
                ("r", camera.CIF + 0x28),
                ("r", camera.CAM_FRAMES),
                ("r", camera.CAM_MODE),
                ("r", camera.CAM_SWITCHES),
            ]
        )
        t = time.time() - t0
        if h != last or t >= tick:
            print(
                "%5.2f s: header %08x (%s), CIF frames %d, line %d, served %d, mode %d, %d switches"
                % (t, h, header_text(h), frames, line & 0xFFFF, served, mode, switches),
                flush=True,
            )
            last = h
            tick = int(t) + 1
        time.sleep(0.03)
    print("raspistill still running:", sensor.proc.poll() is None)
    left = chip.script([("r", a) for a in marks])
    print(
        "full-size buffers, markers at start / middle / end still there:",
        " ".join("%x:%s" % (a, "yes" if v == MARK else "no") for a, v in zip(marks, left)),
    )
    print("frames not passed on (LCD still busy):", chip.peek(camera.CAM_SKIPPED))
finally:
    sensor.stop()
for f in sorted(glob.glob("full_*.jpg")):
    print(f, os.path.getsize(f), "bytes")
