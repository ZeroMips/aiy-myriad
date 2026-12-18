# SPDX-License-Identifier: MIT
"""@package t_cam16
@brief Does the Pi restart at a frame start? With the monitor serving the camera
(mode 4, every frame passed on) and raspistill taking a photo every 2 s, COUNT short
frames (SHORT lines) are sent to the Pi after 5 s, then normal ones again. If the Pi
starts a new picture at each frame start packet, the photos after that are fine;
if it just fills its buffer with whatever lines come, they are shifted from then on.

Usage: t_cam16.py [SHORT [COUNT]] [-full]   (COUNT short frames, default 2; -full: the
whole output set-up again, start_output(), for 5 s instead of rewriting registers)
"""

import glob
import os
import sys
import time

import camera
from myr import Chip

numbers = [int(a) for a in sys.argv[1:] if a[0] != "-"]
short = numbers[0] if numbers else 600
count = numbers[1] if len(numbers) > 1 else 2
for f in glob.glob("tl_*.jpg"):
    os.remove(f)
chip = Chip(6000000, "monitord")
chip.clock(600)
BUFS = (0x83000000, 0x83400000, 0x83800000)
options = ["-tl", "2000", "-w", "1640", "-h", "1232", "-o", "tl_%02d.jpg"]
sensor = camera.Sensor(chip, BUFS, options)
print("camera running", flush=True)


def output(height):
    """@brief Commands: transmitter and LCD set up for frames of @p height lines."""
    regs = camera.tx_controller(camera.WIDTH, height) + camera.lcd_timing(camera.WIDTH, height)
    return [("w", a, v) for a, v in regs] + [("w", camera.CAM + 0x24, camera.WIDTH * 2 * height)]


def full_setup(height):
    """@brief The monitor's service off, the whole output set up for @p height lines, on."""
    chip.poke(camera.CAM_ON, 0)
    camera.start_output(chip, BUFS[2], height=height)
    chip.poke(camera.CAM + 0x24, camera.WIDTH * 2 * height)
    chip.poke(camera.CAM_ON, 1)


try:
    time.sleep(5)
    if "-full" in sys.argv:
        print("full set-up, %d lines at %s" % (short, time.ctime()[11:19]), flush=True)
        full_setup(short)
        time.sleep(5)
        full_setup(camera.HEIGHT)
        print("full set-up, %d lines at %s" % (camera.HEIGHT, time.ctime()[11:19]), flush=True)
        time.sleep(5)
        sys.exit()
    f = sensor.frames()
    t = time.time()
    # short set-up now; the monitor sends the next two frames short (it starts the LCD at each
    # frame end), then the normal set-up again
    chip.script(
        loops=400000000,
        timeout=30,
        cmds=output(short) + [("=", camera.CAM_FRAMES, f + count)] + output(camera.HEIGHT),
    )
    print(
        "two frames of %d lines sent at %s (frames %d..%d)"
        % (short, time.ctime(t)[11:19], f + 1, f + 2),
        flush=True,
    )
    time.sleep(7)
    print("frames passed on:", sensor.frames(), "restarts:", sensor.restarts)
finally:
    sensor.stop()
for f in sorted(glob.glob("tl_*.jpg")):
    print(f, os.path.getsize(f), "bytes", time.ctime(os.path.getmtime(f))[11:19])
