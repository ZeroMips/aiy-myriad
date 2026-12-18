# SPDX-License-Identifier: MIT
"""@package syms
@brief The symbol table left inside Google's image -> private/syms.pkl, and
a search in it.

Entries of 16 bytes (name offset, address, size, info) around 0x8057b670,
names in the string table at 0x8057bf70. The exact start is found by
checking which alignment gives plausible entries.

Usage: syms.py [PATTERN]  (regular expression, case ignored)
"""

import pickle
import re
import struct
import sys

from fwimage import load_segments

STRINGS = 0x8057BF70
for start, data, _ in load_segments():
    if not start <= STRINGS < start + len(data):
        continue
    data = bytes(data)
    names = STRINGS - start

    def plausible(off):
        name, _, _, info = struct.unpack_from("<4I", data, off)
        return name < 0x2400 and (info >> 8 & 255) == 0 and (info & 15) < 7

    for alignment in range(4):
        probe = 0x8057B670 - start - 8 + 4 * alignment
        if all(plausible(probe + 16 * k) for k in range(-3, 4)):
            break
    else:
        print(
            "no alignment",
            [hex(x) for x in struct.unpack_from("<24I", data, 0x8057B670 - start - 32)],
        )
        sys.exit()
    lo = probe
    while plausible(lo - 16):
        lo -= 16
    hi = probe
    while hi < names and plausible(hi):
        hi += 16
    table = []
    while lo < hi:
        name, value, size, info = struct.unpack_from("<4I", data, lo)
        text = data[names + name : data.index(b"\0", names + name)].decode("latin1")
        table.append((text, value, size, info))
        lo += 16
    pickle.dump(table, open("private/syms.pkl", "wb"))
    pattern = sys.argv[1] if len(sys.argv) > 1 else "."
    for name, value, size, info in sorted(table, key=lambda t: t[1]):
        if re.search(pattern, name, re.I):
            print("%08x %6x %06x %s" % (value, size, info, name))
