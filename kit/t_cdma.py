# SPDX-License-Identifier: MIT
"""@package t_cdma
@brief Internal DMA: all channels, odd sizes, 2D cut-outs, chains, random
rectangles and speed.

Usage: t_cdma.py ORDER_ADDR  (CMX address for the transfer orders)
"""

import os
import random
import sys
import time

import cdma
from myr import Chip, ChipError
from shaves import Shaves

chip = Chip(6000000, "monitord")
chip.clock(600)
DDR, CMX = 0x80000000, 0x70000000
ORDER = int(sys.argv[1], 0)
C = cdma.BASE
print(
    "before",
    {
        hex(o): "%08x" % chip.peek(C + o)
        for o in (0x30, 0x38, 0x80, 0x108, 0x150, 0x154, 0x160, 0x168)
    },
)
Shaves(chip)
chip.script(cdma.init())
print(
    "after",
    {hex(o): "%08x" % chip.peek(C + o) for o in (0x30, 0x38, 0x80, 0x108, 0x154, 0x160, 0x168)},
)


def run(orders, ch=1):
    """@brief Chain @p orders at ORDER, start channel @p ch and wait up to 1 s; True when done."""
    words = []
    for i, order in enumerate(orders):
        order = list(order)
        order[0] = ORDER + 48 * (i + 1) if i + 1 < len(orders) else 0
        words += order
    chip.write(ORDER, words)
    try:
        chip.script(cdma.start(ch, ORDER, len(orders)) + [("r", C + 0x108)])
        end = time.time() + 1
    except ChipError as e:
        print(e)
        return False
    while not chip.peek(C + 0x108) >> (ch + 13) & 1:
        if time.time() > end:
            print(
                "  not finished: int %08x status %08x %08x"
                % (chip.peek(C + 0x108), chip.peek(C + 0x38), chip.peek(C + 0x154))
            )
            return False
    return True


for ch in (1, 2, 3, 0):
    for n in (16, 4096, 65536, 100, 3):
        data = os.urandom((n + 3) // 4 * 4 + 16)
        want = data[:n] + bytes(len(data) - n)
        chip.send(DDR, data)
        chip.send(CMX, bytes(len(data)))
        ok_in = run([cdma.order(DDR, CMX, n, ch=ch)], ch)
        right_in = chip.fetch(CMX, len(data)) == want
        chip.send(DDR + 0x100000, bytes(len(data)))
        ok_out = run([cdma.order(CMX, DDR + 0x100000, n, ch=ch)], ch)
        right_out = chip.fetch(DDR + 0x100000, len(data)) == want
        print(
            "channel %d, %d bytes: DDR->CMX %s %s, CMX->DDR %s %s"
            % (ch, n, ok_in, right_in, ok_out, right_out),
            flush=True,
        )

# 2D: cut a 40x30 tile out of a 416 wide picture, and a chain of 3 orders
pic = os.urandom(416 * 64)
chip.send(DDR, pic)
chip.send(CMX, bytes(1200))
run([cdma.order(DDR + 416 * 5 + 7, CMX, 1200, 40, 416, 40, 40)])
got = chip.fetch(CMX, 1200)
print(
    "2D cut-out:", got == b"".join(pic[416 * (5 + y) + 7 : 416 * (5 + y) + 47] for y in range(30))
)
chip.send(CMX, bytes(3 * 4096))
run([cdma.order(DDR + i * 8192, CMX + i * 4096, 4096) for i in range(3)])
print(
    "chain of 3:",
    chip.fetch(CMX, 12288) == b"".join(pic[i * 8192 : i * 8192 + 4096] for i in range(3)),
)

bad = 0
rng = random.Random(4)
for k in range(150):
    w, h = rng.randrange(1, 300), rng.randrange(1, 60)
    src_stride, dst_stride = w + rng.randrange(0, 120), w + rng.randrange(0, 90)
    src_off, dst_off = rng.randrange(0, 40), rng.randrange(0, 40)
    if h * max(src_stride, dst_stride) > 24000:
        h = 24000 // max(src_stride, dst_stride)
    src, dst = (DDR, CMX) if k % 2 else (CMX, DDR + 0x200000)
    data = os.urandom((src_off + src_stride * h + 7) // 4 * 4)
    n = (dst_off + dst_stride * h + 7) // 4 * 4
    want = bytearray(os.urandom(n))
    chip.send(src, data)
    chip.send(dst, want)
    ok = run([cdma.order(src + src_off, dst + dst_off, w * h, w, src_stride, w, dst_stride)])
    for y in range(h):
        want[dst_off + y * dst_stride : dst_off + y * dst_stride + w] = data[
            src_off + y * src_stride : src_off + y * src_stride + w
        ]
    if not ok or chip.fetch(dst, n) != bytes(want):
        bad += 1
print("150 random rectangles, odd sizes and addresses, both ways: %d wrong" % bad)

N = 64
K = 64 * 1024
for name, ends in (
    ("DDR->CMX", lambda i: (DDR + i * K, CMX)),
    ("CMX->DDR", lambda i: (CMX, DDR + i * K)),
):
    chip.write(
        ORDER,
        [
            x
            for i in range(N)
            for x in [ORDER + 48 * (i + 1) if i < N - 1 else 0] + cdma.order(*ends(i), K)[1:]
        ],
    )
    times = []
    for rep in (1, 33):
        t0 = time.time()
        for _ in range(rep):
            chip.script(cdma.start(1, ORDER, N))
            while not chip.peek(C + 0x108) >> 14 & 1:
                pass
        times.append(time.time() - t0)
    print(
        "%s: %.0f MB/s (4 MB chains, includes polling from the Pi)"
        % (name, 32 * N * K / (times[1] - times[0]) / 1e6)
    )
