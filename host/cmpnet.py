# SPDX-License-Identifier: MIT
"""@package cmpnet
@brief Compares every layer in a DDR picture (chip or simulation) with
onnxruntime in 32-bit floats.

Prints layers with a relative error of 2 % or more (all with -v).

Usage: cmpnet.py MODEL.onnx NET.meta DDR.bin IMG.raw [-v]
"""

import pickle
import sys

import numpy as np
import onnx
import onnxruntime as ort

model = onnx.load(sys.argv[1])
meta = pickle.load(open(sys.argv[2], "rb"))
ddr = np.fromfile(sys.argv[3], np.uint8)
img = np.fromfile(sys.argv[4], np.uint8).reshape(416, 416, 3)
names = [o for layer in meta["info"] for o in layer["outs"]]
have = {o.name for o in model.graph.output}
for name in names:  # make every layer an output
    if name not in have:
        model.graph.output.append(onnx.helper.make_empty_tensor_value_info(name))
options = ort.SessionOptions()
options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
session = ort.InferenceSession(
    model.SerializeToString(), options, providers=["CPUExecutionProvider"]
)
results = dict(
    zip(names, session.run(names, {"images": img.transpose(2, 0, 1)[None].astype(np.float32)}))
)
worst = 0
for name in names:
    t = meta["T"][name]
    off = t["addr"] - 0x80000000
    # [plane][y][x][8] in 16-bit floats -> [channel][y][x]
    got = ddr[off : off + t["c"] * t["h"] * t["w"] * 16].view(np.float16)
    got = (
        got.reshape(t["c"], t["h"], t["w"], 8)
        .transpose(0, 3, 1, 2)
        .reshape(-1, t["h"], t["w"])
        .astype(np.float32)
    )
    ref = results[name][0]
    got = got[: ref.shape[0]]
    err = float(np.sqrt(((got - ref) ** 2).mean() / ((ref**2).mean() + 1e-12)))
    worst = max(worst, err) if err == err else 9
    if "-v" in sys.argv or not err < 0.02:
        print(
            name,
            ref.shape,
            "rel. error %.5f, largest value %.1f, largest error %.3f"
            % (err, abs(ref).max(), abs(got - ref).max()),
        )
print("%d layers compared, worst relative error %.5f" % (len(names), worst))
