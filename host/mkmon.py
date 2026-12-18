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

# Camera service (cam_poll): the host switches it on, then pretends that frames end. The waits of
# operation 4 call cam_poll(), so each frame end is handled while the host waits for its effect.
CAM, CIF, LCD = 0x701DE000, 0x30FA0000, 0x30FC0000
B0, B1, B2, LINES = 0x83000000, 0x83400000, 0x83800000, 0x4D2
state = [1, LINES, 5, B1, B0, B1, B2, 1, 0, 1640 * 2 * 1232, 1640 * 2, 1]
end_of_frame = 0xFFFF0000 | LINES
cam_requests = [
    header(1, CAM, len(state)) + state + [xor(state)],
    # frame 6 ends: the wanted frame goes into B0 next, the LCD sends B1
    commands(50, [0, CIF + 0x28, end_of_frame, 0, CIF + 0x20, 6, 1, CAM + 0x1C, 2]),
    commands(50, [2, CAM + 0x0C, 0, 2, CIF + 0xE4, 0, 2, LCD + 0x460, 0, 2, CAM + 0x20, 0]),
    # frame 7 ends in the middle of the next one (missed blanking): nothing happens
    commands(50, [0, CIF + 0x28, 0xFFFF0100, 0, CIF + 0x20, 7, 1, CAM + 0x20, 2]),
    # then its blanking: B0 done, back to B1, the LCD sends B0
    commands(50, [0, CIF + 0x28, end_of_frame, 1, CAM + 0x1C, 3]),
    commands(50, [2, CAM + 0x0C, 0, 2, CIF + 0xE4, 0, 2, LCD + 0x460, 0, 2, CAM + 0x20, 0]),
    header(3, 0, 0),
]
cam_expected = (
    [ACK, xor(state)]
    + [ACK, 0, 0]
    + [ACK, 0, B0, B0, B1, 1, xor([B0, B0, B1, 1])]
    + [ACK, 0x19, 0x19]  # the wait (byte offset 24, + 1) timed out: no frame handled
    + [ACK, 0, 0]
    + [ACK, 0, B1, B1, B0, 2, xor([B1, B1, B0, 2])]
)
end, _ = emu2.run(leon, memory, spi=[struct.pack("<%dI" % len(q), *q) for q in cam_requests])
sent = list(struct.unpack("<%dI" % (len(emu2.run.sent) // 4), bytes(emu2.run.sent)))
print(
    "camera service:", "replies ok" if sent == cam_expected else ("WRONG", [hex(k) for k in sent])
)
assert end == "reset" and sent == cam_expected

# Head decoding (program entry 4, decode_heads()): two small random heads, against a model in Python.
import numpy as np  # noqa: E402


def half_key(h):
    """@brief Order key of a 16-bit float, as in leon/monitor.c."""
    h = 0 if h == 0x8000 else h
    return 0x7FFF - (h & 0x7FFF) if h & 0x8000 else h | 0x8000


rand = np.random.RandomState(4)
threshold = half_key(int(np.float16(-0.85).view(np.uint16)))
params, out, at = 0x70030000, 0x70038000, 0x70040000
words = {}
spec = []
for cells in (6, 3):
    box = rand.uniform(-3, 3, (cells, 8)).astype(np.float16)
    cls = rand.choice([-2.0, -1.0, -0.0, 0.0, 0.5, 1.5], (10, cells, 8)).astype(np.float16)
    if cells == 6:
        box[1:4, 4] = [1.0, -0.85, -0.86]  # passes; exactly the threshold; just below
        cls[:, 1, :] = -2.0  # cell 1: no class reaches the threshold
    spec.append((at, at + 16 * cells, cells, box, cls))
    for addr, data in ((at, box), (at + 16 * cells, cls)):
        for k, w in enumerate(np.frombuffer(data.tobytes(), "<u4")):
            words[addr + 4 * k] = int(w)
    at += 16 * cells * 11
block = [threshold, len(spec), out, 100] + [v for s in spec for v in s[:3]]
for k, w in enumerate(block):
    words[params + 4 * k] = w
model = []
for h, (_, _, cells, box, cls) in enumerate(spec):
    bits = box.view(np.uint16)
    for i in range(cells):
        if half_key(int(bits[i, 4])) < threshold:
            continue
        keys = [half_key(int(cls[c // 8, i, c % 8].view(np.uint16))) for c in range(80)]
        best = keys.index(max(keys))
        if keys[best] < threshold:
            continue
        logit = int(cls[best // 8, i, best % 8].view(np.uint16))
        model += [h << 28 | best << 16 | i, int(bits[i, 4]) | logit << 16]
        model += [int(bits[i, 0]) | int(bits[i, 1]) << 16, int(bits[i, 2]) | int(bits[i, 3]) << 16]
rows = len(model) // 4
prog = [4, params, 0, 0]
dec_requests = [
    header(1, 0x70020000, 4) + prog + [xor(prog)],
    header(7, 0x70020000, 1),
    header(2, out, 1 + 4 * rows),
    header(3, 0, 0),
]
dec_expected = [ACK, xor(prog), ACK, 0, 0, ACK, rows] + model + [xor([rows] + model)]
end, _ = emu2.run(
    leon, {**memory, **words}, spi=[struct.pack("<%dI" % len(q), *q) for q in dec_requests]
)
sent = list(struct.unpack("<%dI" % (len(emu2.run.sent) // 4), bytes(emu2.run.sent)))
print(
    "head decoding: %d of 9 cells," % rows,
    "replies ok" if sent == dec_expected else ("WRONG", [hex(k) for k in sent]),
)
assert end == "reset" and sent == dec_expected and 0 < rows < 9
