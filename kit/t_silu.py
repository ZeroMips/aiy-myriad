# SPDX-License-Identifier: MIT
"""@package t_silu
@brief SiLU on SHAVE 0 (shave/src/ftsilu.c) for all 65536 16-bit inputs,
against silu.host from host/ftsilu.c.
"""

import struct

from myr import Chip
from shaves import Shaves, unpack

chip = Chip(6000000)
shaves = Shaves(chip, 1)
shaves.load(0, *unpack("ftsilu.prog")[0])
d = shaves.data(0)
inputs = struct.pack("<65536H", *range(65536))
host = open("silu.host", "rb").read()
bad = []


def f16(b, i):
    return struct.unpack_from("<e", b, i)[0]


for k in range(0, 65536, 8192):
    chip.send(d + 0x100, inputs[2 * k : 2 * k + 16384])
    chip.write(d, [d + 0x100, d + 0x100 + 16384, 1024])  # in, out, rows of 8
    shaves.run({0: d}, loops=30000000)
    out = chip.fetch(d + 0x100 + 16384, 16384)
    bad += [
        (k + i, f16(inputs, 2 * k + 2 * i), f16(out, 2 * i), f16(host, 2 * k + 2 * i))
        for i in range(8192)
        if out[2 * i : 2 * i + 2] != host[2 * k + 2 * i : 2 * k + 2 * i + 2]
    ]
print("SiLU over all 65536 values: %d differ" % len(bad))
for b in bad[:20]:
    if b[1] == b[1]:  # not NaN
        print(" input %-12g chip %-12g host %g" % b[1:])
print("NaN inputs among them:", sum(b[1] != b[1] for b in bad))
