# SPDX-License-Identifier: MIT
"""@package t_cam8
@brief Camera, step 8: how long does the sensor stream while the Pi's
raspistill gets no frames? Frame counter (CIF0 +0x20) and raspistill's state
every 0.5 s for 25 s.
"""

import subprocess
import time

import camera
from myr import Chip

chip = Chip(6000000, "monitord")
camera.start(chip, 0x83000000)
cam = subprocess.Popen(
    ["raspistill", "-n", "-t", "0"],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
)
t0 = time.time()
try:
    while time.time() - t0 < 25:
        print(
            "%5.1f s  frames %5d  line %08x  raspistill %s"
            % (
                time.time() - t0,
                camera.lines_seen(chip),
                chip.peek(camera.CIF + 0x28),
                "running" if cam.poll() is None else "exited %d" % cam.returncode,
            ),
            flush=True,
        )
        time.sleep(0.5)
finally:
    if cam.poll() is None:
        cam.kill()
    print(cam.stdout.read().decode(errors="replace")[-600:])
