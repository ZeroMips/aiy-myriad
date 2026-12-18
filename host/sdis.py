# SPDX-License-Identifier: MIT
"""@package sdis
@brief SPARC (LEON) view of Google's firmware image, with constants and
strings resolved.

Usage:
- sdis.py func ADDR..        disassemble the functions around these addresses
- sdis.py range START END    disassemble a range
- sdis.py refs CONST..       where a constant is built (sethi) or stored as data

Needs private/seg.pkl (mkseg.py).
"""

import struct
import sys

import capstone

from fwimage import SEGMENTS, read_string, read_word

_md = capstone.Cs(capstone.CS_ARCH_SPARC, capstone.CS_MODE_BIG_ENDIAN)

## "save %sp, -x, %sp": the first instruction of most functions.
SAVE_MASK, SAVE = 0xFFFFE000, 0x9DE3A000


def function_start(addr):
    """@brief Start of the function around @p addr: the nearest save instruction before it."""
    b = addr
    while addr - b < 0x1800:
        w = read_word(b)
        if w is None:
            return b + 4
        if (w & SAVE_MASK) == SAVE:
            return b
        b -= 4
    return addr - 0x40


def function_end(addr):
    """@brief Guess the end of the function at @p addr: the next save instruction."""
    b = addr + 4
    while b - addr < 0x1400:
        w = read_word(b)
        if w is None or (w & SAVE_MASK) == SAVE:
            return b
        b += 4
    return b


def show(addr, end):
    """@brief Print the disassembly of [addr, end).

    Tracks sethi/or/add on registers, so constants built from two
    instructions are shown, with the string at that address if there is one,
    and the address of loads and stores.
    """
    known = {}
    while addr < end:
        w = read_word(addr)
        if w is None:
            break
        insns = list(_md.disasm(struct.pack(">I", w), addr))
        text = "%s %s" % (insns[0].mnemonic, insns[0].op_str) if insns else ".word 0x%08x" % w
        note = ""
        op = w >> 30
        rd = (w >> 25) & 31
        rs1 = (w >> 14) & 31
        imm = (w >> 13) & 1
        simm = w & 0x1FFF
        simm = simm - 0x2000 if simm & 0x1000 else simm
        if op == 0 and (w >> 22) & 7 == 4:  # sethi
            known[rd] = (w & 0x3FFFFF) << 10
        elif op == 2 and (w >> 19) & 63 in (0, 2) and imm and rs1 in known:  # add/or immediate
            if (w >> 19) & 63 == 0:
                known[rd] = (known[rs1] + simm) & 0xFFFFFFFF
            else:
                known[rd] = (known[rs1] | simm) & 0xFFFFFFFF
            string = read_string(known[rd])
            note = "= 0x%x" % known[rd] + (' "%s"' % string.strip()[:70] if string else "")
        elif op == 3 and imm and rs1 in known:  # load/store
            note = "[0x%x]" % ((known[rs1] + simm) & 0xFFFFFFFF)
        elif op == 2:
            known.pop(rd, None)
        if op == 1:  # call
            disp = w & 0x3FFFFFFF
            text = "call 0x%x" % ((addr + (disp << 2)) & 0xFFFFFFFF)
        print("%08x  %-42s %s" % (addr, text, note))
        addr += 4
        if op == 3 and (w >> 19) & 63 < 4:  # loads overwrite rd
            known.pop(rd, None)


def find_refs(const):
    """@brief Print where @p const is built with sethi, and where it is stored as data."""
    for start, data, _ in SEGMENTS:
        for i in range(0, len(data) - 3, 4):
            w = struct.unpack_from("<I", data, i)[0]
            if w >> 30 == 0 and (w >> 22) & 7 == 4 and (w & 0x3FFFFF) << 10 == const & 0xFFFFFC00:
                yield "%s in func %s" % (hex(start + i), hex(function_start(start + i)))
            if w == const:
                yield "data at %s" % hex(start + i)


def main():
    if sys.argv[1] == "func":
        for x in sys.argv[2:]:
            start = function_start(int(x, 0))
            print("### function 0x%x (asked %s)" % (start, x))
            show(start, function_end(start))
    elif sys.argv[1] == "range":
        show(int(sys.argv[2], 0), int(sys.argv[3], 0))
    else:
        for x in sys.argv[2:]:
            for found in find_refs(int(x, 0)):
                print(x, found)


if __name__ == "__main__":
    main()
