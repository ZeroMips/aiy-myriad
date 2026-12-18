# SPDX-License-Identifier: MIT
"""@package t_cam9
@brief Camera, step 9: after the Pi has given up on the sensor ("No data
received"), what brings frames back? Tries: raspistill again; then reset
pulses on the MIPI (SIPP domain bits 18..24) and media subsystem (MSS)
before setting the path up again; then waiting longer.
"""

import subprocess
import time

import camera
from myr import Chip

BUF = 0x83000000
chip = Chip(6000000, "monitord")
camera.start(chip, BUF)


def raspistill():
    """@brief Start raspistill: it starts the sensor and runs until stopped."""
    return subprocess.Popen(
        ["raspistill", "-n", "-t", "0"],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )


def frames_for(seconds):
    """@brief Frames counted by CIF0 in @p seconds."""
    first = camera.lines_seen(chip)
    time.sleep(seconds)
    return camera.lines_seen(chip) - first


def end(proc):
    """@brief Stop raspistill gently (kill it after 3 s)."""
    proc.terminate()
    try:
        proc.wait(3)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()
    return proc.stdout.read().decode(errors="replace").strip().replace("\n", " | ")[-160:]


cam = raspistill()
t = time.time()
while frames_for(1) or time.time() - t < 3:
    pass
print(
    "sensor stopped after %.0f s; raspistill: %s"
    % (time.time() - t, "running" if cam.poll() is None else "exited")
)
print("  output:", end(cam))

cam = raspistill()
print("1. raspistill again: %d frames in 3 s" % frames_for(3))
print("  output:", end(cam))

chip.script(
    [
        ("w", 0x30C10040, 0xFFFFFFFF & ~(0x7F << 18)),
        ("w", 0x30C10040, 0xFFFFFFFF),
        ("w", 0x30F10040, 0),
        ("w", 0x30F10040, 0xFFFFFFFF),
    ]
)
camera.start(chip, BUF)
cam = raspistill()
print("2. after reset pulses and set-up: %d frames in 3 s" % frames_for(3))
print("  output:", end(cam))

cam = raspistill()
print("3. once more, waiting 10 s: %d frames" % frames_for(10))
print("  output:", end(cam))
