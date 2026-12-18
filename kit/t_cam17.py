# SPDX-License-Identifier: MIT
"""@package t_cam17
@brief What does the Pi make of the frames we send? Test patterns instead of camera
frames: the sensor keeps running (raspistill, mode 4, a photo every 2 s) and the
monitor keeps re-arming the CIF, but does not drive the LCD (CAM_OUTPUT = 0); this
script starts the LCD at each frame end with a pattern.
- Phase 1 (5 s): full frames, top half bright, bottom half dark.
- Phase 2 (5 s): frames of SHORT lines (the whole output set up for that height),
  left half bright, right half dark.
If the Pi starts a new picture at each frame start, its phase 2 photos show the
left/right split only in the top SHORT lines; if it just fills its buffer with the
lines that come, the split runs over the whole height.

Usage: t_cam17.py [SHORT] [-regs]   (-regs: for phase 2 only the register writes of a
mode block, camera.tx_controller() and camera.lcd_timing(), not the whole start_output())
"""

import glob
import os
import sys
import time

import camera
from myr import Chip

numbers = [int(a) for a in sys.argv[1:] if a[0] != "-"]
short = numbers[0] if numbers else 600
for f in glob.glob("tl_*.jpg"):
    os.remove(f)
chip = Chip(6000000, "monitord")
chip.clock(600)
BUFS = (0x83000000, 0x83400000, 0x83800000)
P1, P2 = 0x85000000, 0x85400000
W, H = camera.WIDTH, camera.HEIGHT
BRIGHT, DARK = 900, 64


def send_pattern(addr, top_bright):
    """@brief Halves bright / dark: top / bottom, or left / right."""
    line_l = (BRIGHT.to_bytes(2, "little") * (W // 2)) + (DARK.to_bytes(2, "little") * (W // 2))
    bright = BRIGHT.to_bytes(2, "little") * W
    dark = DARK.to_bytes(2, "little") * W
    if top_bright:
        data = bright * (H // 2) + dark * (H - H // 2)
    else:
        data = line_l * H
    for off in range(0, len(data), 1 << 20):
        chip.send(addr + off, data[off : off + (1 << 20)])


send_pattern(P1, True)
send_pattern(P2, False)
options = ["-tl", "2000", "-w", "1640", "-h", "1232", "-o", "tl_%02d.jpg"]
sensor = camera.Sensor(chip, BUFS, options)
chip.poke(camera.CAM + 0x2C, 0)  # the monitor leaves the LCD alone
print("camera running, patterns at %s" % time.ctime()[11:19], flush=True)


def phase(buf, height, seconds):
    """@brief Send @p buf as frames of @p height lines, one per camera frame."""
    t = time.time()
    n = 0
    while time.time() - t < seconds:
        f = sensor.frames()
        chip.script(
            [("=", camera.CAM_FRAMES, f + 1)] + camera.lcd_frame(buf, height=height),
            loops=30000000,
        )
        n += 1
    return n


try:
    print("phase 1 from %s" % time.ctime()[11:19], flush=True)
    n1 = phase(P1, H, 5)
    chip.poke(camera.CAM_ON, 0)
    if "-regs" in sys.argv:
        regs = camera.tx_controller(W, short) + camera.lcd_timing(W, short)
        chip.script([("w", a, v) for a, v in regs])
    else:
        camera.start_output(chip, P2, height=short)
    chip.poke(camera.CAM_ON, 1)
    print("phase 2 from %s (%d frames before)" % (time.ctime()[11:19], n1), flush=True)
    n2 = phase(P2, short, 5)
    print("end at %s (%d frames)" % (time.ctime()[11:19], n2), flush=True)
finally:
    sensor.stop()
for f in sorted(glob.glob("tl_*.jpg")):
    print(f, os.path.getsize(f), "bytes", time.ctime(os.path.getmtime(f))[11:19])
