# SPDX-License-Identifier: MIT
"""@package mkshave
@brief Builds the very first SHAVE start programs (leon/shave1.c) and
shared helpers for boot streams with LEON and SHAVE code.

Layout of these streams: LEON program at 0x70180000, SHAVE code at
0x701C0000, stop stub at 0x701C1000. Every variant is first run in the
emulator (emu.py), which checks the result code it would report.

Run as a script, it builds all variants to build/probe_shv_*.mvcmd.
"""

import os
import struct
import subprocess
import sys

## Repository root.
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT + "/host")
from mkprobe import stream  # noqa: E402

os.makedirs(ROOT + "/build", exist_ok=True)

## Compiler call for LEON code (SPARC v8, no libraries).
LEON_CC = [
    sys.executable,
    "-m",
    "ziglang",
    "cc",
    "-target",
    "sparc-freestanding-none",
    "-mcpu=v8",
    "-Os",
    "-ffreestanding",
    "-fno-sanitize=all",
]


def elf_section(path, name, endian):
    """@brief Contents of one section of an ELF object, with calls resolved.

    Relocations are only supported for SPARC calls and branches
    (R_SPARC_WDISP30, R_SPARC_WDISP22) inside the same section.

    @param path   object file
    @param name   section name, e.g. ".text.start"
    @param endian ">" for SPARC (big endian), "<" for SHAVE objects
    @return the section bytes
    """
    data = open(path, "rb").read()
    (shoff,) = struct.unpack_from(endian + "I", data, 32)
    count, strndx = struct.unpack_from(endian + "HH", data, 48)
    headers = [struct.unpack_from(endian + "10I", data, shoff + 40 * i) for i in range(count)]
    strtab = data[headers[strndx][4] :][: headers[strndx][5]]
    by_name = {strtab[h[0] :].split(b"\0")[0].decode(): h for h in headers}
    print("  sections", {k: h[5] for k, h in by_name.items() if h[2] & 2 and h[5]})
    sec = by_name[name]
    text = bytearray(data[sec[4] : sec[4] + sec[5]])
    rela = by_name.get(".rela" + name)
    if rela:
        assert endian == ">", "relocations in " + path
        symtab = by_name[".symtab"]
        for k in range(rela[5] // 12):
            offset, info, addend = struct.unpack_from(">IIi", data, rela[4] + 12 * k)
            kind = info & 255
            assert kind in (7, 8), "reloc type %d" % kind
            _, value, _, _, _, shndx = struct.unpack_from(
                ">IIIBBH", data, symtab[4] + 16 * (info >> 8)
            )
            assert headers[shndx] == sec
            disp = (value + addend - offset) >> 2
            if kind == 7:  # call
                word = 0x40000000 | (disp & 0x3FFFFFFF)
            else:  # branch
                word = (struct.unpack_from(">I", text, offset)[0] & 0xFFC00000) | (disp & 0x3FFFFF)
            struct.pack_into(">I", text, offset, word)
    return bytes(text)


def add_block(stream_bytes, addr, data):
    """@brief Append a load record (0x8a) for @p data at @p addr, aligned as the ROM wants."""
    while (len(stream_bytes) + 7) % 4:
        stream_bytes += b"\0"
    stream_bytes += b"\x8a" + struct.pack("<IH", addr, len(data) // 4) + data


def build(out, cflags=()):
    """@brief Build one variant of leon/shave1.c with f1 and the stop stub.

    @param out     name: writes build/probe_OUT.mvcmd
    @param cflags extra compiler options, e.g. ["-DARG=11"]
    @return the LEON instruction words
    """
    obj = ROOT + "/build/%s.o" % out
    subprocess.check_call(
        LEON_CC + ["-g0", "-c", ROOT + "/leon/shave1.c", "-o", obj] + list(cflags)
    )
    text = elf_section(obj, ".text.start", ">")
    leon = list(struct.unpack(">%dI" % (len(text) // 4), text))
    import emu

    emu.check(out, leon, cflags)
    full = stream(leon)
    tail = full[-6:]  # the execute record
    body = bytearray(full[:-6])
    for addr, code in (
        (0x701C0000, elf_section(ROOT + "/shave/work/f1.o", ".text.f1", "<")),
        (0x701C1000, elf_section(ROOT + "/shave/work/halt.o", ".text.halt", "<")),
    ):
        code += b"\0" * (-len(code) % 4) + b"\0" * 32
        add_block(body, addr, code)
    while (len(body) + 6) % 8:
        body += b"\0"
    open(ROOT + "/build/probe_%s.mvcmd" % out, "wb").write(bytes(body) + tail)
    print(out, len(body) + 6, "bytes")
    return leon


if __name__ == "__main__":
    import capstone

    leon = build("shv_ok")
    build("shv_wrong", ["-DWANT=0x1234"])
    build("shv_arg", ["-DARG=11", "-DWANT=0x5908"])
    build("shv_cal3", ["-DFORCE=3"])
    build("shv_dnew", ["-DDIAG"])
    build("shv_dold", ["-DDIAG", "-DNOPRE"])
    build("shv_run", ["-DDIAG2"])
    build("shv_rwrong", ["-DDIAG2", "-DWANT=0x1234"])
    build("shv_rarg", ["-DDIAG2", "-DARG=11", "-DWANT=0x5908"])
    build("shv_reason", ["-DDIAG2", "-DREASON"])
    md = capstone.Cs(capstone.CS_ARCH_SPARC, capstone.CS_MODE_BIG_ENDIAN)
    insns = list(md.disasm(struct.pack(">%dI" % len(leon), *leon), 0x70180000))
    print(len(leon), "words,", len(insns), "decoded")
    import collections

    print(collections.Counter(i.mnemonic for i in insns))
    print([i.op_str for i in insns if "%sp" in i.op_str or "%fp" in i.op_str][:10])
