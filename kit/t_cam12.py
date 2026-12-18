# SPDX-License-Identifier: MIT
"""@package t_cam12
@brief Camera, step 12: pass the frames on to the Pi (receiver 0 -> CIF0 ->
DDR -> LCD -> MIPI TX 3), like Google's firmware, and take a photo with
raspistill in the sensor mode the CIF is set up for (-md 4: 1640 x 1232,
2x2 binned). In every vertical blanking the CIF is re-armed into the other
of two buffers and the LCD sends the one just finished.

Usage: t_cam12.py [SECONDS]
"""

import subprocess
import sys
import time

import camera
from myr import Chip

BUFS = (0x83000000, 0x83400000)
BUF = BUFS[0]
seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 5
chip = Chip(6000000, "monitord")
camera.start(chip, BUF)
camera.start_output(chip, BUF)
print(
    "output set up; MIPI TX 3 +0x600..: %s"
    % " ".join("%08x" % v for v in chip.read(camera.MIPI + 0x600, 12))
)
print(
    "PLL status +0x260 %08x, LCD +0 %08x +4 %08x"
    % (chip.peek(camera.MIPI + 0x260), chip.peek(0x30FC0000), chip.peek(0x30FC0004)),
    flush=True,
)
cam = subprocess.Popen(
    [
        "raspistill",
        "-n",
        "-md",
        "4",
        "-w",
        "1640",
        "-h",
        "1232",
        "-t",
        str(int(seconds * 1000)),
        "-o",
        "/home/pi/myr/cam12.jpg",
    ],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
)
t0 = time.time()
rearms = fails = 0
lcd_seen = set()
while cam.poll() is None and time.time() - t0 < seconds + 10:
    if camera.next_frame(chip, BUFS[(rearms + 1) % 2], show=BUFS[rearms % 2]):
        rearms += 1
    else:
        fails += 1
    lcd_seen.add(chip.peek(0x30FC0004))
if cam.poll() is None:
    cam.kill()
    print("raspistill still running after %.0f s: killed" % (seconds + 10))
cam.wait()
print(
    "raspistill exit %d after %.1f s: %s"
    % (cam.returncode, time.time() - t0, cam.stdout.read().decode(errors="replace").strip()[-300:])
)
print(
    "CIF frames %d, re-armed %d times, %d without frames; LCD +4 values %s"
    % (camera.lines_seen(chip), rearms, fails, sorted("%x" % v for v in lcd_seen)[:8])
)
