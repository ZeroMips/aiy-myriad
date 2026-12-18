# SPDX-License-Identifier: MIT
"""@package tabrefs
@brief Which code builds the address of Google's SHAVE table 0x80626e74,
and who calls those functions.
"""

from fwimage import read_word
from sdis import function_start
from xref import SETHI, callers

functions = set()
for a in SETHI.get(0x80626C00, []):
    for k in range(1, 12):
        w = read_word(a + 4 * k)
        if w and w >> 30 == 2 and (w >> 13) & 1 and (w & 0x1FFF) == 0x274:  # or/add 0x274
            functions.add(function_start(a))
for f in sorted(functions):
    print(hex(f), "callers", callers(f)[:8])
