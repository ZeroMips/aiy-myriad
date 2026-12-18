# SPDX-License-Identifier: MIT
"""@package t_cam14
@brief Where does the monitor's camera service miss frames? Counts the frames
passed on to the Pi while the host is idle, while the network runs, while
data is fetched, and during many small scripts (as the box decoding does).

Usage: t_cam14.py NET [RASPISTILL OPTIONS]   (NET.blob/.meta from host/yolox.py ... -cam)
"""

import pickle
import sys
import time

import camera
import cdma
from myr import Chip
from shaves import Shaves, unpack

net = sys.argv[1]
meta = pickle.load(open(net + ".meta", "rb"))
blob = open(net + ".blob", "rb").read()
chip = Chip(6000000, "monitord")
chip.clock(600)
shaves = Shaves(chip)
progs = unpack("yolo.prog")
for i in range(12):
    shaves.load(i, *progs[i])
chip.script(cdma.init())
for off in range(0, len(blob), 1 << 20):
    chip.send(meta["blob"] + off, blob[off : off + (1 << 20)])
chip.send(meta["tab"], meta["table"])
BUFS = (meta["raw"], meta["raw"] + 0x400000, meta["raw"] + 0x800000)
sensor = camera.Sensor(chip, BUFS, sys.argv[2:])


def measure(name, work):
    """@brief Run @p work, print the frames passed on and the frames the CIF saw."""
    f0, c0, t0 = sensor.frames(), chip.peek(camera.CIF + 0x20), time.time()
    work()
    f1, c1, t1 = sensor.frames(), chip.peek(camera.CIF + 0x20), time.time()
    print(
        "%-28s %5.2f s: %3d frames passed on, %3d frame ends at the CIF (%4.1f / %4.1f fps)"
        % (name, t1 - t0, f1 - f0, c1 - c0, (f1 - f0) / (t1 - t0), (c1 - c0) / (t1 - t0)),
        flush=True,
    )


try:
    measure("idle (sleep 3 s)", lambda: time.sleep(3))
    if len(sys.argv) > 2:
        measure("idle again (sleep 3 s)", lambda: time.sleep(3))
        sys.exit()
    measure("peek loop 3 s", lambda: [chip.peek(camera.CAM_FRAMES) for _ in range(300)])
    measure("network x 8", lambda: [chip.prog(meta["prog"], meta["n"]) for _ in range(8)])
    measure("fetch 1 MB x 8", lambda: [chip.fetch(meta["img"], 1 << 20) for _ in range(8)])
    measure(
        "scripts of 4000 reads x 8",
        lambda: [chip.script([("r", meta["img"] + 4 * k) for k in range(4000)]) for _ in range(8)],
    )
finally:
    sensor.stop()
