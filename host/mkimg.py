# SPDX-License-Identifier: MIT
"""@package mkimg
@brief Photo -> YOLOX input: 416x416 BGR bytes.

The photo is scaled to fit and put in the upper left corner; the rest is
grey 114, as YOLOX was trained.

Usage: mkimg.py PHOTO OUT.raw
"""

import sys

import numpy as np
from PIL import Image, ImageOps

photo = ImageOps.exif_transpose(Image.open(sys.argv[1])).convert("RGB")
scale = min(416 / photo.width, 416 / photo.height)
photo = photo.resize((int(photo.width * scale), int(photo.height * scale)), Image.BILINEAR)
out = np.full((416, 416, 3), 114, np.uint8)
out[: photo.height, : photo.width] = np.asarray(photo)[:, :, ::-1]  # RGB -> BGR
out.tofile(sys.argv[2])
