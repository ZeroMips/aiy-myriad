# SPDX-License-Identifier: MIT
"""@package t_sobel
@brief Sobel filter (shave/src/sobel.c) on a 320x240 picture: 12 SHAVEs with
20 rows each, then one SHAVE doing all; pixels against the reference
(host/img.py), and the pure calculation time.
"""

import time

from myr import Chip
from shaves import Shaves, unpack

W, H, N = 320, 240, 12
ROWS = H // N
pic = open("pic.raw", "rb").read()
ref = open("ref.raw", "rb").read()
chip = Chip(6000000)
shaves = Shaves(chip)
progs = unpack("sobel.prog")
for i in range(N):
    shaves.load(i, *progs[i])


def put():
    """@brief Each SHAVE gets its rows plus one above and below."""
    for i in range(N):
        chip.send(shaves.data(i) + 0x40, pic[i * ROWS * W : (i * ROWS + ROWS + 2) * W])


def get():
    return b"".join(chip.fetch(shaves.data(i) + 0x4000, ROWS * W) for i in range(N))


def job(i, rep, at):
    """@brief Commands that write the job for the rows of SHAVE @p i at @p at: in, out, width, rows, repeats."""
    return (
        ("w", at, shaves.data(i) + 0x40 + W),
        ("w", at + 4, shaves.data(i) + 0x4000),
        ("w", at + 8, W),
        ("w", at + 12, ROWS),
        ("w", at + 16, rep),
    )


def parallel(rep):
    """@brief All 12 SHAVEs on their own rows; returns seconds."""
    pre = [x for i in range(N) for x in job(i, rep, shaves.data(i))]
    t = time.time()
    shaves.run({i: shaves.data(i) for i in range(N)}, pre)
    return time.time() - t


def one(rep, k=0):
    """@brief SHAVE @p k does the rows of all 12, one after the other; returns seconds."""
    t = time.time()
    for i in range(N):
        shaves.run({k: shaves.data(k) + 0x3000}, list(job(i, rep, shaves.data(k) + 0x3000)))
    return time.time() - t


for i in range(N):
    chip.send(shaves.data(i) + 0x4000, bytes(ROWS * W))
t = time.time()
put()
t1 = time.time()
parallel(1)
t2 = time.time()
out = get()
t3 = time.time()
open("edge.raw", "wb").write(out)
print(
    "12 SHAVEs: %d of %d pixels equal to the reference; send %.0f ms, start+run %.1f ms, fetch %.0f ms"
    % (
        sum(a == b for a, b in zip(out, ref)),
        len(ref),
        (t1 - t) * 1e3,
        (t2 - t1) * 1e3,
        (t3 - t2) * 1e3,
    )
)
for i in range(N):
    chip.send(shaves.data(i) + 0x4000, bytes(ROWS * W))
one(1)
out = get()
print("1 SHAVE: %d of %d pixels equal" % (sum(a == b for a, b in zip(out, ref)), len(ref)))
a = (parallel(2001) - parallel(1)) / 2000
b = (one(201) - one(1)) / 200
print(
    "pure calculation per picture: 12 SHAVEs %.4f ms, 1 SHAVE %.4f ms, ratio %.1f"
    % (a * 1e3, b * 1e3, b / a)
)
