# SPDX-License-Identifier: MIT
"""@package t_mact
@brief The vector unit's multiply-accumulate instructions on SHAVE 1
(shave/src/mact.c): rounding against three models, and speed against
VAU.MUL.f16.

Rounding: random 8-term dot products (per lane) are compared with
- "f16 steps": round to 16 bits after every multiply and every add (what
  yolo.c does now with MUL/ADD),
- "f16 fma": product exact, round after every add,
- "f32 acc": products and sum in 32-bit floats, rounded once at the end.

Usage: t_mact.py [TRIALS]
"""

import sys
import time

import numpy as np

from myr import Chip
from shaves import Shaves, unpack

trials = int(sys.argv[1]) if len(sys.argv) > 1 else 200
chip = Chip(6000000)
print("clock", chip.clock(600))
shaves = Shaves(chip, 2)
shaves.load(1, *unpack("mact.prog")[1])
d = shaves.data(1)
rng = np.random.RandomState(7)


def f16(x):
    """@brief Round to 16-bit float (numpy: IEEE, nearest even)."""
    return np.float16(x).astype(np.float64)


def models(a, b):
    """@brief The three models for one lane: a, b 8 values each."""
    steps = f16(f16(a[0]) * f16(b[0]))
    fma = f16(a[0] * b[0])
    for i in range(1, 8):
        steps = f16(steps + f16(a[i] * b[i]))
        fma = f16(fma + a[i] * b[i])
    acc = f16(np.float32(sum(np.float32(a[i]) * np.float32(b[i]) for i in range(8))))
    p16 = [f16(a[i] * b[i]) for i in range(8)]
    p16_f32 = np.float32(p16[0])
    for i in range(1, 8):
        p16_f32 = np.float32(p16_f32 + np.float32(p16[i]))
    exact = f16(sum(a[i] * b[i] for i in range(8)))
    return steps, fma, acc, f16(p16_f32), f16(sum(p16)), exact


match = {
    name: [0, 0] for name in ("f16 steps", "f16 fma", "f32 acc", "p16 sum32", "p16 exact", "exact")
}
restart = 0
lanes = 0
raw = []
for t in range(trials):
    a = rng.uniform(-2, 2, (8, 8)).astype(np.float16)
    b = rng.uniform(-2, 2, (8, 8)).astype(np.float16)
    chip.write(d, [0, 0])
    chip.send(d + 4 * 16, a.tobytes() + b.tobytes())
    shaves.run({1: d})
    got = np.frombuffer(chip.fetch(d + 20 * 16, 3 * 16), np.float16).reshape(3, 8)
    raw.append(np.concatenate([a, b, got]))
    for lane in range(8):
        ref = models(a[:, lane].astype(np.float64), b[:, lane].astype(np.float64))
        for (name, m), r in zip(match.items(), ref):
            m[0] += got[0][lane] == r
            m[1] += got[1][lane] == r
        two = f16(f16(a[1][lane]) * f16(b[1][lane]) + f16(a[2][lane]) * f16(b[2][lane]))
        restart += abs(float(got[2][lane]) - two) < 2e-3
        lanes += 1
np.save("mact.npy", np.array(raw))  # per trial: a (8x8), b (8x8), results (3x8)
print("lanes compared:", lanes)
for name, m in match.items():
    print("%-10s back to back %4d, with NOPs %4d" % (name, m[0], m[1]))
print("MACPZ restarts the accumulator (a1*b1 + a2*b2):", restart, "of", lanes)

# spacing: products 2^i (a = 2^i, b = 1), so each sum shows which terms arrived
a = np.array([[2.0**i] * 8 for i in range(8)], np.float16)
b = np.ones((8, 8), np.float16)
chip.write(d, [3, 0])
chip.send(d + 4 * 16, a.tobytes() + b.tobytes())
shaves.run({1: d})
got = np.frombuffer(chip.fetch(d + 20 * 16, 3 * 16), np.float16).reshape(3, 8)
for k in range(3):
    v = int(got[k][0])
    print(
        "NOP %d between: sum %5d = terms %s (all lanes equal: %s)"
        % (k, v, [i for i in range(8) if v >> i & 1], bool((got[k] == got[k][0]).all()))
    )


def timed(mode, rounds):
    chip.write(d, [mode, rounds])
    t = time.time()
    shaves.run({1: d}, loops=400000000, timeout=60)
    return time.time() - t


for mode, name in ((1, "MACP"), (2, "MUL")):
    t1, t2 = timed(mode, 1000000), timed(mode, 3000000)
    per = (t2 - t1) / (2000000 * 64)
    print("%s: %.2f ns per instruction = %.2f cycles at 600 MHz" % (name, per * 1e9, per * 600e6))
