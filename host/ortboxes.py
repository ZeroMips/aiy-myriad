# SPDX-License-Identifier: MIT
"""@package ortboxes
@brief Reference boxes from the original network in 32-bit floats (onnxruntime).

The exported model already applies the sigmoids, but the boxes are still
offsets in grid cells; they are decoded here like kit/yolo_post.py does.

Usage: ortboxes.py MODEL.onnx IMG.raw
"""

import sys

import numpy as np
import onnxruntime as ort

sys.path.insert(0, "kit")
from yolo_post import COCO, nms  # noqa: E402

img = np.fromfile(sys.argv[2], np.uint8).reshape(416, 416, 3)
session = ort.InferenceSession(sys.argv[1], providers=["CPUExecutionProvider"])
rows = session.run(None, {"images": img.transpose(2, 0, 1)[None].astype(np.float32)})[0][0]
found = []
cells = [
    (stride, i % (416 // stride), i // (416 // stride))
    for stride in (8, 16, 32)
    for i in range((416 // stride) ** 2)
]
for r, (stride, gx, gy) in zip(rows, cells):
    k = int(r[5:].argmax())
    score = float(r[4] * r[5 + k])
    if r[4] >= 0.3 and score >= 0.3:
        x = (r[0] + gx) * stride
        y = (r[1] + gy) * stride
        w = np.exp(r[2]) * stride
        h = np.exp(r[3]) * stride
        found.append((score, k, x - w / 2, y - h / 2, x + w / 2, y + h / 2))
for b in nms(found):
    print("%-14s %.3f  %s" % (COCO[b[1]], b[0], " ".join("%.0f" % x for x in b[2:])))
