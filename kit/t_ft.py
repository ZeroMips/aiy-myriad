# SPDX-License-Identifier: MIT
"""@package t_ft
@brief 16-bit float operations on SHAVE 0 (shave/src/ft.c) with random
inputs; writes inputs and results to ft.out for host/ftsilu.c to check.
"""

import random
import struct

from myr import Chip
from shaves import Shaves, unpack

chip = Chip(6000000)
shaves = Shaves(chip, 1)
shaves.load(0, *unpack("ft.prog")[0])
d = shaves.data(0)
n = 1000  # rows of 8 values
rng = random.Random(5)


def random_f16():
    return struct.pack("<e", rng.uniform(-4, 4) * 2 ** rng.randint(-6, 6))


x = b"".join(random_f16() for _ in range(8 * n))
y = b"".join(random_f16() for _ in range(8 * n))
chip.send(d + 0x100, x)
chip.send(d + 0x100 + 16 * n, y)
# job: 5 arrays (x, y, three results), then the row count
chip.write(d, [d + 0x100 + 16 * n * k for k in range(5)] + [n])
shaves.run({0: d}, loops=30000000)
open("ft.out", "wb").write(
    x + y + b"".join(chip.fetch(d + 0x100 + 16 * n * k, 16 * n) for k in (2, 3, 4))
)
