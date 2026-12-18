# SPDX-License-Identifier: MIT
"""@package t_live
@brief YOLOX on live camera frames, all on the Myriad.

The Pi starts the sensor (raspistill); the Myriad passes every frame on to
the Pi (kit/camera.py Sensor, served by the monitor itself: cam_poll() in
leon/monitor.c), so the Pi's exposure and white balance work. The CIF writes
frames to DDR; when asked, the monitor puts the next frame into the buffer
the network reads. The network's first layer (op 5
in shave/src/yolo.c) makes the 416 x 312 picture from the raw frame, then
YOLOX runs. Before each frame a few raw lines are read to set exposure
and white balance in the camera layer's colour table (every 4th frame).

Usage: t_live.py NET [FRAMES] [-save] [-nopass] [-- RASPISTILL OPTIONS]
  NET    NET.blob/.meta from host/yolox.py ... -cam
  -nopass  do not pass the frames on to the Pi (it then stops the sensor
           every 10 to 20 s, and raspistill is restarted)
  -save  also fetch each picture (live_N.raw, 416x416 BGR) and boxes (live.txt)
"""

import pickle
import sys
import time

import numpy as np

import camera
import cdma
from myr import Chip
from shaves import Shaves, unpack
from yolo_post import COCO, decoded

args = sys.argv[1:]
cam_opts = args[args.index("--") + 1 :] if "--" in args else []
args = args[: args.index("--")] if "--" in args else args
net = args[0]
frames = int(args[1]) if len(args) > 1 and args[1][0] != "-" else 10
save = "-save" in args
meta = pickle.load(open(net + ".meta", "rb"))
assert meta.get("raw"), "plan the network with -cam"
blob = open(net + ".blob", "rb").read()
LINE = camera.WIDTH * 2

chip = Chip(6000000, "monitord")
print("clock", chip.clock(600))
shaves = Shaves(chip)
progs = unpack("yolo.prog")
for i in range(12):
    shaves.load(i, *progs[i])
chip.script(cdma.init())
for off in range(0, len(blob), 1 << 20):
    chip.send(meta["blob"] + off, blob[off : off + (1 << 20)])
chip.send(meta["tab"], meta["table"])
chip.send(meta["img"], bytes([114]) * (416 * 416 * 3))  # grey letterbox below the picture
## The network reads frames at meta["raw"]; the CIF alternates between the two buffers after it.
BUFS = (meta["raw"], meta["raw"] + 0x400000, meta["raw"] + 0x800000)
assert BUFS[2] + camera.WIDTH * 2 * (camera.HEIGHT + camera.EMBEDDED) <= meta["blob"]
sensor = camera.Sensor(chip, BUFS, cam_opts, output="-nopass" not in args)
print("camera running", flush=True)


def colour_table():
    """@brief Exposure and white balance from 8 line pairs of the current frame.

    @return the 3 x 1024 byte table (B, G, R) for the camera layer, and the gains
    """
    rows = []
    for k in range(8):
        y = camera.EMBEDDED + (k * 2 + 1) * camera.HEIGHT // 16 // 2 * 2
        rows.append(np.frombuffer(chip.fetch(meta["raw"] + y * LINE, 2 * LINE), "<u2"))
    p = np.stack(rows).reshape(8, 2, -1).astype(float) - 64
    b, r = p[:, 0, 0::2], p[:, 1, 1::2]
    g = np.concatenate([p[:, 0, 1::2], p[:, 1, 0::2]])
    means = np.array([b.mean(), g.mean(), r.mean()]).clip(1)
    white = means[1] / means  # grey world
    top = max(np.percentile(g, 98), 8)  # 98 % of green below 240
    v = np.arange(1024) - 64.0
    table = [
        (np.clip(v * w * 240 / 255 / top, 0, 1) ** (1 / 2.2) * 255).round().astype(np.uint8)
        for w in white
    ]
    return b"".join(t.tobytes() for t in table), white, top


log = open("live.txt", "w") if save else None
last_stamp = None
sensor.request()
start = time.time()
try:
    for n in range(frames):
        t0 = time.time()
        while not sensor.wait():
            print("  (sensor had stopped: raspistill restarted, %d so far)" % sensor.restarts)
            sensor.request()
        if n % 4 == 0:
            table, white, top = colour_table()
        stamp = chip.fetch(meta["raw"] + LINE * 600, 64)
        fresh = stamp != last_stamp
        last_stamp = stamp
        chip.send(meta["lut"], table)
        t1 = time.time()
        failed = chip.prog(meta["prog"], meta["n"])
        t2 = time.time()
        if failed:
            print("frame %d: program stopped at entry %d" % (n, failed - 1))
            break
        sensor.request()  # the next frame arrives while the boxes are decoded
        rows = chip.peek(meta["dec"]["out"])
        found = decoded(meta["dec"], chip.read(meta["dec"]["out"] + 4, 4 * rows))
        t3 = time.time()
        text = ", ".join("%s %.2f" % (COCO[b[1]], b[0]) for b in found) or "-"
        print(
            "frame %2d%s: wait+table %3.0f ms, network %3.0f ms, %3d rows, boxes %3.0f ms | gains %.2f %.2f %.2f, "
            "white at %3.0f | %s"
            % (
                n,
                "" if fresh else " (old)",
                (t1 - t0) * 1e3,
                (t2 - t1) * 1e3,
                rows,
                (t3 - t2) * 1e3,
                *white,
                top,
                text,
            ),
            flush=True,
        )
        if save:
            # the picture stays until the next run of the network
            open("live_%d.raw" % n, "wb").write(chip.fetch(meta["img"], 416 * 416 * 3))
            for b in found:
                log.write(
                    "%d %s %.3f %s\n" % (n, COCO[b[1]], b[0], " ".join("%.1f" % v for v in b[2:]))
                )
    took = time.time() - start
    passed = sensor.frames()
    print(
        "%d frames in %.1f s (%.2f fps); %d frames passed on to the Pi (%.1f fps), %d restarts"
        % (frames, took, frames / took, passed, passed / took, sensor.restarts)
    )
finally:
    sensor.stop()
