# SPDX-License-Identifier: MIT
"""@package mkmon
@brief Builds the SPI monitor (leon/monitor.c) -> build/probe_monitor.mvcmd,
and checks it in the emulator with a set of requests and expected replies.
"""

import random
import struct

import emu2
from mkdump import build_dump

MAGIC, ACK, NAK = 0x4D594D31, 0x4F4B4159, 0x4E4F4E4F


def xor(values):
    """@brief XOR of all values."""
    x = 0
    for v in values:
        x ^= v
    return x


def header(op, addr, n):
    """@brief Request header with its check word."""
    return [MAGIC, op, addr, n, op ^ addr ^ n ^ MAGIC]


def commands(limit, cmds):
    """@brief Operation 4 request: commands of 3 words, @p limit loops for waits."""
    n = len(cmds) // 3
    return [MAGIC, 4, limit, n, 4 ^ limit ^ n ^ MAGIC] + cmds + [xor(cmds)]


leon, memory = build_dump("monitor", "monitor.c", at=0x701C0000)
rng = random.Random(3)
data = [rng.getrandbits(32) for _ in range(20)]
x = xor(data)
big = [rng.getrandbits(32) for _ in range(2000)]
big_x = xor(big)
requests = [
    [0x31000000] + header(1, 0x70010000, 20) + data + [x],  # junk before the magic, write
    header(2, 0x70010000, 20),  # read back
    [MAGIC, 2, 0x70010000, 1, 0],  # bad check word
    header(1, 0x70010100, 1) + [5, 6],  # bad data check
    commands(50, [0, 0x70010200, 7, 1, 0x70010200, 7, 2, 0x70010200, 0, 2, 0x70010000, 0]),
    commands(50, [3, 0x70010300, 9, 2, 0x70010300, 0, 2, 0x70010304, 0]),  # 64-bit write
    commands(50, [1, 0x70010200, 8, 2, 0x70010200, 0]),  # wait that times out
    header(5, 0x70020000, 2000) + big,  # DMA write
    header(2, 0x701DF000, 2),  # its result
    header(6, 0x70020000, 2000),  # DMA read
    header(3, 0, 0),  # chip reset
]
expected = (
    [ACK, x]
    + [ACK]
    + data
    + [x]
    + [NAK, 0]
    + [NAK, 5]
    + [ACK, 0, 7, data[0], 7 ^ data[0]]
    + [ACK, 0, 9, 1, 8]
    + [ACK, 1, 0, 1]
    + [ACK, 1, big_x, 1 ^ big_x]
    + [ACK]
    + big
    + [big_x]
)
end, _ = emu2.run(leon, memory, spi=[struct.pack("<%dI" % len(q), *q) for q in requests])
sent = list(struct.unpack("<%dI" % (len(emu2.run.sent) // 4), bytes(emu2.run.sent)))
print(
    "monitor",
    len(leon),
    "words, emulated",
    end,
    "replies ok" if sent == expected else ("WRONG", [hex(k) for k in sent]),
)
assert end == "reset" and sent == expected
