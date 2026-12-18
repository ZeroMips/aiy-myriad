# SPDX-License-Identifier: MIT
"""@package cgates
@brief Every place in Google's firmware that forms a CPR clock-enable or
reset register address (0x10F00000 + x).
"""

import collections

from fwimage import read_word
from sdis import function_start
from xref import SETHI

uses = collections.defaultdict(list)
for a in SETHI.get(0x10F00000, []):
    reg = (read_word(a) >> 25) & 31
    for k in range(1, 40):
        w = read_word(a + 4 * k)
        if w is None:
            break
        if (
            w >> 30 in (2, 3) and ((w >> 14) & 31) == reg and (w >> 13) & 1
        ):  # immediate use of that register
            uses[0x10F00000 + (w & 0x1FFF)].append(
                (hex(a + 4 * k), "ld/st" if w >> 30 == 3 else "or", hex(function_start(a)))
            )
for addr, places in sorted(uses.items()):
    print(hex(addr), len(places), places[:4])
