# SPDX-License-Identifier: MIT
"""@package t_prof
@brief Where does a whole YOLOX run wait? Runs the network once with the
monitor's profiling on (PROF_ON in leon/monitor.c): every program entry that
waits stores its loop count. The counts are turned into milliseconds with the
time of the whole run and summed per layer: waiting for DMA (kind 1) and for
the SHAVEs (kind 3).

Writes prof.txt (per layer) and profraw.txt (ms per loop, then the loop count of
every entry).

Usage: t_prof.py NET IMG [TOP]   (NET.blob/.meta from host/yolox.py; TOP layers listed)
"""

import pickle
import struct
import sys
import time

import cdma
from myr import Chip
from shaves import Shaves, unpack

net, img = sys.argv[1:3]
top = int(sys.argv[3]) if len(sys.argv) > 3 else 25
meta = pickle.load(open(net + ".meta", "rb"))
blob = open(net + ".blob", "rb").read()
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
chip.send(meta["img"], open(img, "rb").read())

CAM = 0x701DE000
PROF_ON, PROF_AT, PROF_MAGIC = CAM + 0xE00, CAM + 0xE04, 0x50524F46
## Loop counts go to DDR right after the blob.
prof = (meta["blob"] + meta["size"] + 0xFFFF) & ~0xFFFF
n = meta["n"]


def run():
    """@brief The whole program once; returns milliseconds."""
    t = time.time()
    failed = chip.prog(meta["prog"], n)
    assert not failed, "program stopped at entry %d" % (failed - 1)
    return (time.time() - t) * 1e3


plain = min(run() for _ in range(3))
chip.write(prof, [0] * n)
chip.write(PROF_AT, [prof])
chip.write(PROF_ON, [PROF_MAGIC])
profiled = run()
chip.write(PROF_ON, [0])
loops = struct.unpack("<%dI" % n, chip.fetch(prof, 4 * n))
kinds = struct.unpack("<%dI" % (4 * n), chip.fetch(meta["prog"], 16 * n))[0::4]
total = sum(loops)
per = profiled / total  # ms per loop, an upper bound: the time outside waits is ignored
print(
    "whole run %.1f ms, with profiling %.1f ms; %d wait loops, %.3f us per loop"
    % (plain, profiled, total, per * 1e3)
)
rows = []
for k, layer in enumerate(meta["info"]):
    sl = range(layer["first"], layer["first"] + layer["count"])
    dma = sum(loops[i] for i in sl if kinds[i] == 1) * per
    shv = sum(loops[i] for i in sl if kinds[i] == 3) * per
    rows.append((dma + shv, k, layer["op"], layer["name"], dma, shv, layer["est"] * 1e3))
print(
    "waiting for DMA %.1f ms, for SHAVEs %.1f ms"
    % (sum(r[4] for r in rows), sum(r[5] for r in rows))
)
print(" #  op    name    total    DMA  SHAVEs  planned")
for r in sorted(rows, reverse=True)[:top]:
    print("%2d  %-5s %-5s %6.2f %6.2f %6.2f %8.2f" % (r[1], r[2], r[3], r[0], r[4], r[5], r[6]))
open("profraw.txt", "w").write("%.6f\n" % per + "\n".join(map(str, loops)))
open("prof.txt", "w").write(
    "\n".join("%d %s %s %.3f %.3f %.3f" % (r[1], r[2], r[3], r[4], r[5], r[6]) for r in rows)
)
