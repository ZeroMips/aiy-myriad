# SPDX-License-Identifier: MIT
"""@package t_cam6
@brief Camera input, step 6: receiver 0 -> CIF0 -> DDR, the way Google's
passthrough driver does it (register writes from host/lemu.py runs of
0x80404dec and 0x804009b0). Captures while the Pi's camera runs, saves the
buffer to cam6.raw (1640 x 1234, 16 bits per pixel).

Usage: t_cam6.py [WIDTH HEIGHT]   (default 1640 1232, the IMX219 binned mode)
"""

import subprocess
import sys
import time

from myr import Chip

MIPI, CIF = 0x30C00000, 0x30FA0000
BUF = 0x81000000
W, H = (int(sys.argv[1]), int(sys.argv[2])) if len(sys.argv) > 2 else (1640, 1232)
LINES = H + 2  # the sensor sends 2 lines of embedded data first
SIZE = W * 2 * LINES

SIPP_ON = [
    ("w", 0x10F00008, 0x6001000E),
    ("w", 0x10F0000C, 0x40),
    ("w", 0x30F10044, 0xFFFFFFFF),
    ("w", 0x30F10040, 0xFFFFFFFF),
    ("w", 0x30C10044, 0xFFFFFFFF),
    ("w", 0x30C10040, 0xFFFFFFFF),
]
# aux clocks (config 0x10F00070 + 4 * bit = source << 28 | num << 16 | den): CIF0 (7), LCD (9),
# MEDIA (19) source 6 at 1/1, MIPI_ECFG and MIPI_CFG (22, 23) source 6 at 1/12
AUX_ON = [
    ("w", 0x10F0008C, 0x60010001),
    ("w", 0x10F00094, 0x60010001),
    ("w", 0x10F000BC, 0x60010001),
    ("w", 0x10F000C8, 0x6001000C),
    ("w", 0x10F000CC, 0x6001000C),
]
AUX_BITS = 1 << 7 | 1 << 9 | 1 << 19 | 1 << 22 | 1 << 23
RX0 = [
    ("w", MIPI + 0x230, 1),
    ("w", MIPI + 0x230, 0),
    ("w", MIPI + 0x234, 1),
    ("w", MIPI + 0x238, 1),
    ("w", MIPI + 0x240, 0),
    ("w", MIPI + 0x238, 0),
    ("w", MIPI + 0x234, 0),
    ("w", MIPI + 0x200, 0x00000001),
    ("w", MIPI + 0x200, 0x00010001),
    ("w", MIPI + 0x200, 0x01010101),
    ("w", MIPI + 0x234, 1),
    ("w", MIPI + 0x238, 1),
    ("w", MIPI + 0x240, 0x44),
    ("w", MIPI + 0x238, 0),
    ("w", MIPI + 0x234, 0),
    ("w", MIPI + 0x240, 0x14),
    ("w", MIPI + 0x238, 1),
    ("w", MIPI + 0x238, 0),
    ("w", MIPI + 0x300, 0x0F3F0015),
    ("w", MIPI + 0x334, 8),
    ("w", MIPI + 0x3A0, 0x800),
]
ROUTE = [("w", 0x30C10000, 1), ("w", 0x30C10004, 1), ("w", 0x30C1000C, 0)]  # receiver 0 -> CIF
CIF0 = [
    ("w", CIF + 0x174, 0),
    ("w", CIF + 0x178, W - 1),
    ("w", CIF + 0x17C, 0),
    ("w", CIF + 0x184, 0),
    ("w", CIF + 0x188, LINES - 1),
    ("w", CIF + 0x18C, 0),
    ("w", CIF + 0x14, 0x100),
    ("w", CIF + 0x10, 1),
    ("w", CIF + 0xD4, 0),
    ("w", CIF + 0xD8, 0x1A),
    ("w", CIF + 0x2C, 0),
    ("w", CIF + 0x30, 0),
    ("w", CIF + 0x34, W - 1),
    ("w", CIF + 0x38, LINES - 1),
    ("w", CIF + 0xE4, BUF),
    ("w", CIF + 0xF0, BUF),
    ("w", CIF + 0x100, SIZE),
    ("w", CIF + 0x104, SIZE),
    ("w", CIF + 0xEC, 2 * W),
    ("w", CIF + 0xE8, 2 * W),
    ("w", CIF + 0xE0, 0x600),
    ("w", CIF + 0x18, W - 1),
    ("w", CIF + 0x1C, LINES - 1),
    ("w", CIF, 0x100001),
    # start, as Google's passthrough start (0x8006b6bc) and 0x8040093c: clear status, DMA on
    ("w", CIF + 0xC, 0xFFFFF),
    ("w", CIF + 0xE4, BUF),
    ("w", CIF + 0xF0, BUF),
    ("w", CIF + 0xE0, 0x601),
    ("w", CIF, 0x100001),
]

chip = Chip(6000000, "monitord")
MARK = bytes([0xA5, 0x5A]) * 32768
for off in (0, SIZE // 2, SIZE - 65536):
    chip.send(BUF + off, MARK)
chip.script(SIPP_ON + AUX_ON)
chip.poke(0x10F000F0, chip.peek(0x10F000F0) | AUX_BITS)
chip.script(RX0 + ROUTE)
cif_before = chip.read(CIF, 128)
chip.script(CIF0)
base = chip.read(CIF, 128)
print(
    "CIF after set-up:",
    " ".join("%03x:%08x" % (4 * i, v) for i, v in enumerate(base) if v),
    flush=True,
)
cam = subprocess.Popen(
    ["raspistill", "-n", "-t", "3000", "-o", "/home/pi/myr/cam6.jpg"],
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
)
print("raspistill started", flush=True)
seen = {}
t0 = time.time()
while time.time() - t0 < 6:
    v = chip.read(CIF, 128)
    for i, (a, b) in enumerate(zip(base, v)):
        if a != b:
            seen.setdefault(4 * i, []).append(b)
    time.sleep(0.05)
for k, vals in sorted(seen.items()):
    print(
        "  CIF %03x: %d changes, values %s" % (k, len(vals), sorted({"%x" % x for x in vals})[:8]),
        flush=True,
    )
print(
    "MIPI header %08x, errors %s" % (chip.peek(MIPI + 0x338), chip.read(MIPI + 0x340, 9)),
    flush=True,
)
cam.kill()
cam.wait()
t = time.time()
frame = b"".join(chip.fetch(BUF + off, min(1 << 20, SIZE - off)) for off in range(0, SIZE, 1 << 20))
print("fetched %d bytes in %.1f s" % (len(frame), time.time() - t))
open("cam6.raw", "wb").write(frame)
for off in (0, SIZE // 2, SIZE - 65536):
    print(
        "  at %7d: still marked %s, first bytes %s"
        % (off, frame[off : off + 64] == MARK[:64], frame[off : off + 16].hex())
    )
