# SPDX-License-Identifier: MIT
"""@package img
@brief Test picture for the Sobel filter (kit/t_sobel.py) and its reference.

Usage: img.py PHOTO -> build/pic.raw (grey 320x240 plus one border row above
and below), build/ref.raw (expected edges), build/pic.png
"""

import sys

import numpy as np
from PIL import Image

im = Image.open(sys.argv[1]).convert("L")
w, h = im.size
k = min(w / 4, h / 3)  # largest 4:3 cut-out around the centre
im = im.crop((int(w / 2 - 2 * k), int(h / 2 - 1.5 * k), int(w / 2 + 2 * k), int(h / 2 + 1.5 * k)))
im = im.resize((320, 240), Image.LANCZOS)
pic = np.pad(np.asarray(im), ((1, 1), (0, 0)), "edge")
pic.tofile("build/pic.raw")
p = pic.astype(int)
above, mid, below = p[:-2], p[1:-1], p[2:]
gx = above[:, 2:] - above[:, :-2] + 2 * (mid[:, 2:] - mid[:, :-2]) + below[:, 2:] - below[:, :-2]
gy = (
    below[:, :-2]
    - above[:, :-2]
    + 2 * (below[:, 1:-1] - above[:, 1:-1])
    + below[:, 2:]
    - above[:, 2:]
)
edges = np.zeros((240, 320), np.uint8)
edges[:, 1:-1] = np.minimum(255, abs(gx) + abs(gy))
edges.tofile("build/ref.raw")
im.save("build/pic.png")
