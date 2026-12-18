# SPDX-License-Identifier: MIT
"""@package show
@brief Boxes from a simulated DDR (host/sim.c output).

Usage: show.py NET.meta DDR.bin
"""

import pickle
import sys

sys.path.insert(0, "kit")
from yolo_post import COCO, boxes, heads  # noqa: E402

meta = pickle.load(open(sys.argv[1], "rb"))
ddr = open(sys.argv[2], "rb").read()


def get(addr, n):
    return ddr[addr - 0x80000000 : addr - 0x80000000 + n]


for b in boxes(heads(meta, get)):
    print("%-14s %.3f  %s" % (COCO[b[1]], b[0], " ".join("%.0f" % x for x in b[2:])))
