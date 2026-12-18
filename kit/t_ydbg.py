# SPDX-License-Identifier: MIT
"""@package t_ydbg
@brief Debugging one YOLOX layer entry by entry.

Runs all layers before L normally, then layer L one program entry at a
time, stops at the first SHAVE that did not stop properly and shows its
job and registers, then compares the layer's outputs with the simulation
(bit distances, first differences).

Usage: t_ydbg.py L   (needs tiny.blob/.meta, room.raw, room.ref, yolo.prog)
"""

import collections
import pickle
import struct
import sys

import cdma
from myr import Chip
from shaves import Shaves, unpack

meta = pickle.load(open("tiny.meta", "rb"))
blob = open("tiny.blob", "rb").read()
target = int(sys.argv[1])
chip = Chip(6000000, "monitord")
chip.clock(600)
shaves = Shaves(chip)
progs = unpack("yolo.prog")
for i in range(12):
    shaves.load(i, *progs[i])
chip.script(cdma.init())
for off in range(0, len(blob), 1 << 20):
    chip.send(meta["blob"] + off, blob[off : off + (1 << 20)])
chip.send(meta["tab"], meta["table"])
chip.send(meta["img"], open("room.raw", "rb").read())
for layer in meta["info"][:target]:
    assert chip.prog(meta["prog"] + 16 * layer["first"], layer["count"]) == 0
layer = meta["info"][target]
words = chip.read(meta["prog"] + 16 * layer["first"], 4 * layer["count"])
entries = [words[i : i + 4] for i in range(0, len(words), 4)]
for k, e in enumerate(entries):
    failed = chip.prog(meta["prog"] + 16 * (layer["first"] + k), 1)
    if e[0] == 3:  # after waiting for SHAVEs: did the ones in its mask stop properly?
        halts = [chip.peek(shaves.reg(i) + 0x100C) for i in range(12)]
        stuck = [i for i in range(12) if e[1] >> i & 1 and halts[i] != 0x3F000]
        if stuck:
            print("entry", k, "halt", ["%x" % x for x in halts])
            bad = stuck[0]
            print("job of SHAVE", bad, ["%x" % x for x in chip.read(e[3] + 64 * bad, 16)])
            break
    if failed:
        print("entry", k, e, "failed")
        break
else:
    print("layer", target, "ran through")
for r in (0x1000, 0x1004, 0x1008, 0x100C, 0x1010, 0x1014, 0x1018, 0x101C, 0x1020, 0x1024, 0x1028):
    print("%x: %08x" % (r, chip.peek(shaves.reg(0) + r)), end="  ")
print()
print("i regs", ["%08x" % x for x in chip.read(shaves.reg(0) + 0x1180, 32)])
sim = open("room.ref", "rb").read()


def compare(out):
    """@brief Compare one output tensor with the simulation."""
    q = meta["T"][out]
    nbytes = q["c"] * q["h"] * q["w"] * 16
    got = chip.fetch(q["addr"], nbytes)
    ref = sim[q["addr"] - 0x80000000 :][:nbytes]
    got_bits = struct.unpack("<%dh" % (nbytes // 2), got)
    ref_bits = struct.unpack("<%dh" % (nbytes // 2), ref)
    got_f = struct.unpack("<%de" % (nbytes // 2), got)
    ref_f = struct.unpack("<%de" % (nbytes // 2), ref)
    dist = [abs(a - b) for a, b in zip(got_bits, ref_bits)]
    print(
        "bit distance",
        sorted(collections.Counter(min(x, 9) for x in dist).items()),
        "largest value difference %.4f" % max(abs(a - b) for a, b in zip(got_f, ref_f)),
    )
    print("examples", [(got_f[i], ref_f[i]) for i in range(64) if got_bits[i] != ref_bits[i]][:8])
    wrong = [i // 2 for i in range(0, nbytes, 2) if got[i : i + 2] != ref[i : i + 2]]
    print(
        out,
        "differ: %d of %d" % (len(wrong), nbytes // 2),
        "first",
        wrong[:5],
        "planes",
        sorted({i // (q["h"] * q["w"] * 8) for i in wrong})[:20],
        "rows",
        sorted({i // 8 // q["w"] % q["h"] for i in wrong})[:30],
    )


for out in layer["outs"]:
    compare(out)
