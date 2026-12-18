# SPDX-License-Identifier: MIT
"""@package shv
@brief SHAVE build: C file -> assembly -> object -> program for one SHAVE's memory slice.

Intel's compiler, assembler and linker run under Wine in a container
(shave/movi.sh, shave/host.c); work files live in shave/work/.

Slice layout: +0 stop stub (the return address), +0x10 code and constants
(at most 0x8000), +0x8000 data, stack downwards from +0x1FFF0.

Run as a script: shv.py NAME ENTRY builds shave/src/NAME.c for slice 0.
"""

import os
import re
import struct
import subprocess
import sys

## Repository root.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
## Work folder of the tools (seen as /work inside the container).
WORK = ROOT + "/shave/work/"
os.makedirs(ROOT + "/build", exist_ok=True)

## Stop stub at +0: BRU.SWIH 0x1f, padded to 16 bytes.
STOP = bytes.fromhex("47fd0050") + b"\0" * 12


def run_tool(out, *args, **env):
    """@brief Run one of Intel's tools through shave/movi.sh.

    @param out  output file name in WORK
    @param args tool and arguments, e.g. "cc", "f1.c", "x", ...
    @param env  extra environment, e.g. LDS for the linker script
    @return the tool's messages
    """
    if os.path.exists(WORK + out):
        os.remove(WORK + out)
    result = subprocess.run(
        [ROOT + "/shave/movi.sh", *args],
        env=dict(os.environ, OUTF=out, **env),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    text = result.stdout.decode(errors="replace").replace("\r", "")
    if result.returncode or not os.path.exists(WORK + out):
        raise SystemExit("tool failed: %s\n%s" % (args[0], text[-3000:]))
    return text


def inline_includes(name):
    """@brief Source of shave/src/NAME with every `#include "x"` replaced by the file (the compiler gets one file)."""
    source = open(ROOT + "/shave/src/" + name).read()
    return re.sub(r'#include "(.*?)"', lambda m: inline_includes(m.group(1)), source)


def build(name, entry, slice_no=0, opt="-O2", cflags=(), math=False, quiet=False):
    """@brief Compile, assemble and link shave/src/NAME.c.

    @param name     source name without ".c"
    @param entry    function the SHAVE starts at
    @param slice_no CMX slice to link for (= SHAVE number)
    @param opt      optimisation option
    @param cflags   extra compiler options
    @param math     link Intel's math library
    @param quiet    no message
    @return (entry address, slice image)
    """
    open(WORK + name + ".c", "w").write(inline_includes(name + ".c"))
    run_tool(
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
        opt,
        "-x",
        "c",
        name + ".c",
        "-ffunction-sections",
        "-fdata-sections",
        "-fno-jump-tables",  # jump tables are miscompiled
        *cflags,
        "-o",
        "-"
    )
    run_tool(name + ".o", "as", name + ".s", "x", "--cv", "ma2450", "--noSPrefixing")
    return link(name, entry, slice_no, math, quiet)


def link(name, entry, slice_no=0, math=False, quiet=False):
    """@brief Link WORK/NAME.o for one slice and cut out the slice image.

    @return (entry address, image bytes from slice offset 0)
    """
    base = 0x70000000 + 0x20000 * slice_no
    script = (
        "ENTRY(%s)\nSECTIONS { . = %#x; .text : { *(.text*) } . = ALIGN(16); "
        ".data : { *(.rodata*) *(.data*) *(.bss*) *(COMMON) } "
        "/DISCARD/ : { *(.comment*) *(.note*) } }\n"
    ) % (entry, base + 0x10)
    open(WORK + "s%d.ld" % slice_no, "w").write(script)
    run_tool(
        name + ".elf",
        "ld",
        name + ".o",
        "x",
        "-flavor",
        "gnu",
        "-EL",
        "-e",
        entry,
        "-z",
        "max-page-size=0x10",
        "--gc-sections",
        *(["Z:\\mvc\\lib\\mlibm.a"] if math else []),
        LDS="s%d.ld" % slice_no
    )
    elf = open(WORK + name + ".elf", "rb").read()
    start, phoff = struct.unpack_from("<II", elf, 24)
    (count,) = struct.unpack_from("<H", elf, 44)
    image = bytearray(STOP)
    for i in range(count):
        kind, offset, vaddr, _, filesz, memsz = struct.unpack_from("<6I", elf, phoff + 32 * i)
        if kind == 1 and memsz:  # PT_LOAD
            at = vaddr - base
            assert 0x10 <= at and at + memsz <= 0x8000, (hex(vaddr), memsz)
            if len(image) < at + memsz:
                image += bytes(at + memsz - len(image))
            image[at : at + filesz] = elf[offset : offset + filesz]
    if not quiet:
        print("%s: entry %08x, %d bytes" % (name, start, len(image)))
    return start, bytes(image)


if __name__ == "__main__":
    print([hex(x) if isinstance(x, int) else x[:48].hex() for x in build(sys.argv[1], sys.argv[2])])
