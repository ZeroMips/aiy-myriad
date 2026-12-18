# SPDX-License-Identifier: MIT
"""@package mkdump
@brief Builds boot streams of LEON programs that report over the pulse wire
(leon/dump1.c, leon/spidump.c), and the SPI monitor (via mkmon.py).

Each variant runs in the emulator (emu2.py) first; the frames it would send
are decoded (dec.py) and checked.

Usage: mkdump.py [variant..]  (default: all variants)
"""

import os
import shutil
import struct
import subprocess
import sys

import dec
import emu2
import shv
import vec
from mkprobe import stream
from mkshave import LEON_CC, ROOT, add_block, elf_section


def build_shave_test_object(name):
    """@brief Build shave/work/NAME.o of the first experiments if it is missing (f1.c, mac.c, halt.s)."""
    os.makedirs(shv.WORK, exist_ok=True)
    if os.path.exists(shv.WORK + name + ".o"):
        return
    if name == "halt":
        shutil.copy(ROOT + "/shave/src/halt.s", shv.WORK + "halt.s")
    else:
        shutil.copy(ROOT + "/shave/src/%s.c" % name, shv.WORK + name + ".c")
        shv.run_tool(
            name + ".s",
            "cc",
            name + ".c",
            "x",
            "-cc1",
            "-triple",
            "shave",
            "-target-cpu",
            "ma2450",
            "-S",
            "-O2",
            "-x",
            "c",
            name + ".c",
            "-ffunction-sections",
            "-o",
            "-",
        )
    shv.run_tool(name + ".o", "as", name + ".s", "x", "--cv", "ma2450", "--noSPrefixing")


def build_dump(out, src, cflags=(), code="f1", at=0x701C0000, data=None, fn=None):
    """@brief Build a boot stream: LEON program, SHAVE function and stop stub, optional data.

    @param out     name: writes build/probe_OUT.mvcmd
    @param src     LEON source in leon/
    @param cflags extra compiler options
    @param code    SHAVE function (object in shave/work) loaded at @p at
    @param at      SHAVE code address; the stop stub goes to at+0x1000, data to at+0x2000
    @param data    optional bytes for at+0x2000
    @param fn      unused here (the emulator's SHAVE model, see VARIANTS)
    @return (LEON words, {address: word} of the loaded memory) for the emulator
    """
    obj = ROOT + "/build/%s.o" % out
    subprocess.check_call(
        LEON_CC
        + ["-fno-builtin", "-g0", "-c", ROOT + "/leon/" + src, "-o", obj, "-DCODE=%#xu" % at]
        + list(cflags)
    )
    text = elf_section(obj, ".text.start", ">")
    leon = list(struct.unpack(">%dI" % (len(text) // 4), text))
    full = stream(leon)
    tail = full[-6:]  # the execute record
    body = bytearray(full[:-6])
    memory = {}
    for name in (code, "halt"):
        build_shave_test_object(name)
    blocks = (
        (at, elf_section(ROOT + "/shave/work/%s.o" % code, ".text." + code, "<")),
        (at + 0x1000, elf_section(ROOT + "/shave/work/halt.o", ".text.halt", "<")),
    )
    for addr, block in blocks:
        block += b"\0" * (-len(block) % 4) + b"\0" * 32
        add_block(body, addr, block)
        for i in range(0, len(block), 4):
            memory[addr + i] = struct.unpack_from("<I", block, i)[0]
    if data:
        add_block(body, at + 0x2000, data)
        for i in range(0, len(data), 4):
            memory[at + 0x2000 + i] = struct.unpack_from("<I", data, i)[0]
    while (len(body) + 6) % 8:
        body += b"\0"
    open(ROOT + "/build/probe_%s.mvcmd" % out, "wb").write(bytes(body) + tail)
    return leon, memory


## Variants: name -> build_dump() options, plus "src" (default dump1.c),
## "frames" (frame tags expected) and "fn" (SHAVE model for the emulator).
VARIANTS = {
    "spidump": dict(src="spidump.c", frames=[9, 9]),
    "mac": vec.variant(1),
    "mac2": vec.variant(2),
    "macnofunc": dict(vec.variant(1), code="halt", fn=lambda mem, arg: arg),
    "arg11": dict(cflags=["-DARG=11"], at=0x70000000),
    "arg1000": dict(cflags=["-DARG=1000"], at=0x70000000),
    "nofunc": dict(code="halt", at=0x70000000),
    "plain0": dict(at=0x70000000),
    "dump1": dict(),
    "rstclk": dict(cflags=["-DRSTCLK"]),
    "rstall": dict(cflags=["-DRSTALL"]),
    "slice0": dict(cflags=["-DRSTCLK"], at=0x70000000),
    "slice0all": dict(cflags=["-DRSTALL"], at=0x70000000),
}

if __name__ == "__main__":
    for name in sys.argv[1:] or VARIANTS:
        opts = dict(VARIANTS[name])
        src = opts.pop("src", "dump1.c")
        want = opts.pop("frames", [1, 2, 3, 4, 5, 6, 7] + [8] * ("data" in opts))
        leon, memory = build_dump(name, src, **opts)
        end, edges = emu2.run(leon, memory, VARIANTS[name].get("fn") or emu2.f1)
        frames = dec.frames(dec.words(edges))
        assert end == "reset" and [tag for tag, _, ok in frames if ok] == want, frames
        print(name, "emulated ok")
        if "data" in VARIANTS[name]:
            vec.check(frames, VARIANTS[name]["data"], name != "macnofunc")
