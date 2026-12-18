# SPDX-License-Identifier: MIT
"""@package t_cam11
@brief Camera, step 11: restarting after the sensor stopped. After each
restart: CIF frame counter and line, MIPI receiver 0's last header
(+0x338) and lane status (+0x210), with 0 s and 5 s pause between stopping
and starting raspistill.
"""

import subprocess
import time

import camera
from myr import Chip

BUF = 0x83000000
M = camera.MIPI
chip = Chip(6000000, "monitord")


def raspistill():
    """@brief Start raspistill: it starts the sensor and runs until stopped."""
    return subprocess.Popen(
        ["raspistill", "-n", "-t", "0"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def end(proc):
    """@brief Stop raspistill gently (kill it after 3 s)."""
    proc.terminate()
    try:
        proc.wait(3)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def state():
    """@brief CIF frame counter and line, receiver 0's last packet header and lane status."""
    frames, line, header, lanes = chip.script(
        [("r", camera.CIF + 0x20), ("r", camera.CIF + 0x28), ("r", M + 0x338), ("r", M + 0x210)]
    )
    return "frames %4d line %08x header %08x lanes %04x" % (frames, line, header, lanes)


camera.start(chip, BUF)
cam = raspistill()
t = time.time()
last = -1
while True:
    time.sleep(1)
    f = camera.lines_seen(chip)
    if f == last and time.time() - t > 3:
        break
    last = f
print("stopped after %.0f s: %s" % (time.time() - t, state()))
for pause in (0, 5):
    end(cam)
    print("raspistill ended:", state())
    time.sleep(pause)
    camera.start(chip, BUF)
    print("set up again (pause %d s): %s" % (pause, state()))
    chip.script([("w", M + 0x338, 0)])
    cam = raspistill()
    for k in range(6):
        time.sleep(0.5)
        print("  %.1f s: %s" % (0.5 * k + 0.5, state()), flush=True)
end(cam)
