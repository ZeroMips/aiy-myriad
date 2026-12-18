# SPDX-License-Identifier: MIT
"""@package t_yolo
@brief The whole YOLOX network on the chip.

Loads the SHAVE kernels, the blob and the picture, runs the network layer
by layer (with times) and in one go, optionally compares every layer with
the simulation on the host bit for bit, times 5 runs and prints the boxes.

Usage: t_yolo.py NET IMG.raw [SIM.bin | -] [-v]
  NET      NET.blob and NET.meta from host/yolox.py
  SIM.bin  DDR picture from host/sim.sh (- = no comparison)
  -v       time of every layer
"""

import pickle
import struct
import sys
import time

import cdma
from myr import Chip
from shaves import Shaves, unpack
from yolo_post import COCO, boxes, decoded, heads

net, img = sys.argv[1:3]
meta = pickle.load(open(net + ".meta", "rb"))
blob = open(net + ".blob", "rb").read()
chip = Chip(6000000, "monitord")
print("clock", chip.clock(600))
shaves = Shaves(chip)
progs = unpack("yolo.prog")
for i in range(12):
    shaves.load(i, *progs[i])
chip.script(cdma.init())
t = time.time()
for off in range(0, len(blob), 1 << 20):
    chip.send(meta["blob"] + off, blob[off : off + (1 << 20)])
chip.send(meta["tab"], meta["table"])
print("blob sent in %.1f s" % (time.time() - t), flush=True)
t = time.time()
chip.send(meta["img"], open(img, "rb").read())
print("picture sent in %.0f ms" % ((time.time() - t) * 1e3))


def dump_shaves():
    """@brief State of every SHAVE that is not stopped, with its job."""
    out = ""
    for i in range(12):
        r = shaves.reg(i)
        halt = chip.peek(r + 0x100C)
        if halt != 0x3F000:
            time.sleep(0.2)
            job = chip.peek(r + 0x11C8)
            job_addr = job & ~63 if job >> 24 == 0x70 else 0x701A2000
            out += "SHAVE %d halt %x pc %08x, again %x pc %08x, i18 %08x job %s\n" % (
                i,
                halt,
                chip.peek(r + 0x1024),
                chip.peek(r + 0x100C),
                chip.peek(r + 0x1024),
                chip.peek(r + 0x11C8),
                " ".join("%x" % x for x in chip.read(job_addr, 16)),
            )
    return out


def failure(entry):
    """@brief Description of a failed program entry."""
    return (
        dump_shaves()
        + "stopped at entry %d; DMA %08x %08x; SHAVEs "
        % (entry - 1, chip.peek(0x78802108), chip.peek(0x78802038))
        + " ".join(
            "%x:%08x" % (chip.peek(shaves.reg(i) + 0x100C), chip.peek(shaves.reg(i) + 0x1024))
            for i in range(12)
        )
    )


total = 0
for k, layer in enumerate(meta["info"]):
    t = time.time()
    failed = chip.prog(meta["prog"] + 16 * layer["first"], layer["count"])
    ms = (time.time() - t) * 1e3
    total += ms
    if failed:
        print(k, layer["name"], failure(failed))
        break
    flags = [chip.peek(shaves.reg(i) + 0x100C) & 0xFFF for i in range(12)]
    if any(flags):
        print("   SHAVE status bits after layer", k, ["%x" % x for x in flags])
    if "-v" in sys.argv:
        print(
            "%2d %-5s %-5s %6.2f ms, planned %6.2f"
            % (k, layer["op"], layer["name"], ms, layer["est"] * 1e3)
        )
print(
    "sum of layers %.0f ms, planned %.0f"
    % (total, sum(layer["est"] for layer in meta["info"]) * 1e3)
)


def whole():
    """@brief Run the whole program; returns (failed entry or 0, milliseconds)."""
    t = time.time()
    failed = chip.prog(meta["prog"], meta["n"])
    return failed, (time.time() - t) * 1e3


if len(sys.argv) > 3 and sys.argv[3][0] != "-":
    sim = open(sys.argv[3], "rb").read()
    for name in ("layer by layer", "one go"):
        if name == "one go":
            chip.send(0x80100000, bytes(1 << 20))  # spoil the first layers' outputs
            failed, ms = whole()
            print("whole network in one go: %.1f ms" % ms, failure(failed) if failed else "")
        same = count = 0
        for layer in meta["info"]:
            for out in layer["outs"]:
                q = meta["T"][out]
                nbytes = q["c"] * q["h"] * q["w"] * 16
                got = chip.fetch(q["addr"], nbytes)
                ref = sim[q["addr"] - 0x80000000 :][:nbytes]
                count += nbytes // 2
                if got == ref:
                    same += nbytes // 2
                else:
                    wrong = [i for i in range(0, nbytes, 2) if got[i : i + 2] != ref[i : i + 2]]
                    same += nbytes // 2 - len(wrong)

                    def f16(b, i):
                        return struct.unpack_from("<e", b, i)[0]

                    print(
                        out,
                        q["c"],
                        q["h"],
                        q["w"],
                        "%d of %d values differ, first at %d: chip %g host %g"
                        % (
                            len(wrong),
                            nbytes // 2,
                            wrong[0] // 2,
                            f16(got, wrong[0]),
                            f16(ref, wrong[0]),
                        ),
                        flush=True,
                    )
        print("%s: %d of %d values bit-exact" % (name, same, count), flush=True)
times = [whole()[1] for _ in range(5)]
print("whole network: " + " ".join("%.1f" % x for x in times) + " ms")


def many(addrs):
    """@brief 16-byte rows at many addresses, with as few requests as possible."""
    if len(addrs) < 10:
        return [
            struct.pack("<4I", *chip.script([("r", a + 4 * k) for k in range(4)])) for a in addrs
        ]
    values = chip.script([("r", a + 4 * k) for a in addrs for k in range(4)])
    return [struct.pack("<4I", *w) for w in zip(*[iter(values)] * 4)]


t = time.time()
found = boxes(heads(meta, chip.fetch, many))
print("boxes from the whole heads in %.0f ms" % ((time.time() - t) * 1e3))
t = time.time()
rows = chip.peek(meta["dec"]["out"])
from_rows = decoded(meta["dec"], chip.read(meta["dec"]["out"] + 4, 4 * rows))
print(
    "boxes from the %d rows of the LEON in %.0f ms: %s"
    % (rows, (time.time() - t) * 1e3, "the same" if from_rows == found else "DIFFERENT")
)
for b in found:
    print("%-14s %.3f  %s" % (COCO[b[1]], b[0], " ".join("%.0f" % v for v in b[2:])))
