# SPDX-License-Identifier: MIT
"""@package shavetest
@brief First SHAVE programs, called one at a time on SHAVE 0 (f1.bin,
mac.bin, halt.bin from host/mkdump.py).

- f1: integer function with random inputs
- mac: 16 multiply-adds in 32-bit floats against Python, bit for bit
- control: without a function the data stays as it was
"""

import random
import struct
import time

from myr import Chip
from shave import Shave0, words


def load_bin(name):
    return open(name + ".bin", "rb").read()


def f32(v):
    """@brief Round to a 32-bit float."""
    return struct.unpack("<f", struct.pack("<f", v))[0]


chip = Chip(6000000)
shave = Shave0(chip, load_bin("f1"), load_bin("halt"))
rng = random.Random(11)
ok = 0
N = 100
for _ in range(N):
    n = rng.randrange(0, 20000)
    ok += shave.call(n) == ((n * n * 7 + 3) & 0xFFFFFFFF) ^ 0x5A5A
print("f1 with random input: %d of %d right" % (ok, N))
shave.load(load_bin("mac"))
ok = bits = 0
t = time.time()
for _ in range(N):
    v = [f32(rng.uniform(-100, 100)) for _ in range(36)]
    chip.write(shave.DATA, words(struct.pack("<36f", *v)))
    marker = shave.call(shave.DATA)
    got = chip.read(shave.DATA, 16)
    want = words(
        struct.pack("<16f", *[f32(v[i] + f32(v[16 + i] * v[32 + i % 4])) for i in range(16)])
    )
    ok += marker == 0x600D and got == want
    bits += sum(a == b for a, b in zip(got, want))
print(
    "mac with random data: %d of %d blocks right, %d of %d values bit-exact, %.1f ms per call with transfers"
    % (ok, N, bits, 16 * N, (time.time() - t) / N * 1e3)
)
shave.load(load_bin("halt"))
v = words(struct.pack("<36f", *v))
chip.write(shave.DATA, v)
marker = shave.call(shave.DATA, stop=shave.CODE)
print(
    "control without function: marker %08x, data unchanged: %s"
    % (marker, chip.read(shave.DATA, 16) == v[:16])
)
