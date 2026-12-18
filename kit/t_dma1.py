# SPDX-License-Identifier: MIT
"""@package t_dma1
@brief The AHB DMA controller (0x20200000), driven from Python: identity,
then memory-to-memory copies inside CMX with 8 and 32-bit transfers.
"""

import random

from myr import Chip, ChipError

chip = Chip(6000000)
DMA = 0x20200000
peek = chip.peek
print(
    "type %08x version %08x params" % (peek(DMA + 0x3F8), peek(DMA + 0x3FC)),
    ["%08x" % peek(DMA + k) for k in range(0x3C8, 0x3F8, 8)],
)
print(
    "cfg %08x chen %08x raw %08x ch0 ctl %08x cfg %08x %08x"
    % tuple(peek(DMA + k) for k in (0x398, 0x3A0, 0x2C0, 0x18, 0x40, 0x44))
)
rng = random.Random(2)
SRC, DST = 0x701C0000, 0x701C8000
for n in (4, 16, 64, 1024, 4000):
    for width in (0, 2):  # byte and 32-bit transfers
        data = [rng.getrandbits(32) for _ in range(n // 4)]
        chip.write(SRC, data)
        chip.write(DST, [0] * (n // 4 + 1))
        items = n >> width
        try:
            values = chip.script(
                [
                    ("w", DMA + 0x398, 1),  # controller on
                    ("w", DMA + 0x338, 1),  # unmask transfer done
                    ("w", DMA + 0x358, 1),  # unmask error
                    ("w", DMA, SRC),
                    ("w", DMA + 8, DST),
                    ("w", DMA + 0x10, 0),
                    ("w", DMA + 0x18, width << 1 | width << 4 | 1 << 11 | 1 << 14),  # widths, burst
                    ("w", DMA + 0x1C, items),
                    ("w", DMA + 0x40, 0),
                    ("w", DMA + 0x44, 0),
                    ("w", DMA + 0x3A0, 0x101),  # channel 0 on
                    ("=", DMA + 0x2C0, 1),  # transfer done
                    ("r", DMA + 0x2E0),
                    ("r", DMA + 0x3A0),
                ],
                loops=200000,
            )
            got = chip.read(DST, n // 4 + 1)
            print(
                "copy %d bytes, width %d: %s, next word %08x, err %x"
                % (n, 8 << width, "ok" if got[:-1] == data else "WRONG", got[-1], values[0])
            )
        except ChipError as e:
            print(
                "copy %d bytes, width %d: %s | raw tfr %x err %x chen %x"
                % (n, 8 << width, e, peek(DMA + 0x2C0), peek(DMA + 0x2E0), peek(DMA + 0x3A0))
            )
