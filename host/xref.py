# SPDX-License-Identifier: MIT
"""@package xref
@brief Cross references in Google's firmware: who calls a function, and
where a constant's upper bits are built (sethi).

Run as a script, it prints what was looked up while finding how Google
powers and starts the SHAVEs.
"""

import re
import struct

from fwimage import SEGMENTS, read_word
from sdis import function_start

## call target -> [addresses of the calls]
CALLS = {}
## value of a sethi (upper 22 bits) -> [addresses]
SETHI = {}
for _start, _data, _ in SEGMENTS:
    for _i in range(0, len(_data) - 3, 4):
        _w = struct.unpack_from("<I", _data, _i)[0]
        _a = _start + _i
        if _w >> 30 == 1:
            CALLS.setdefault((_a + ((_w & 0x3FFFFFFF) << 2)) & 0xFFFFFFFF, []).append(_a)
        if _w >> 30 == 0 and (_w >> 22) & 7 == 4:
            SETHI.setdefault((_w & 0x3FFFFF) << 10, []).append(_a)


def callers(target):
    """@brief [(call address, function containing it)] as hex strings."""
    return [(hex(x), hex(function_start(x))) for x in CALLS.get(target, [])]


if __name__ == "__main__":
    for t in (0x8057AF74, 0x8057BAC4, 0x80626E74):  # SHAVE tables
        print(hex(t), [hex(read_word(t + 4 * i) or 0) for i in range(-4, 14)])
    for name, t in (
        ("power_on", 0x80406A20),
        ("power_off", 0x80407004),
        ("set_windows", 0x80409E08),
        ("reset_fn", 0x80405B24),
    ):
        print(name, hex(t), "callers", callers(t)[:12])
    for v in (0x8057AC00, 0x8057B800, 0x80626C00, 0x80626800):
        print("sethi", hex(v), [(hex(x), hex(function_start(x))) for x in SETHI.get(v, [])][:20])
    for pattern in (
        b"Shave %d is not powered",
        b"Shave reset ",
        b"port/myriad/common/runtime/leon/shave.cc",
        b"!in_use_[shave_id_]",
    ):
        for start, data, _ in SEGMENTS:
            for m in re.finditer(re.escape(pattern), bytes(data)):
                a = start + m.start()
                while (
                    read_word(a & ~3) is not None and data[a - 1 - start] != 0
                ):  # back to the string start
                    a -= 1
                print(
                    pattern.decode(),
                    hex(a),
                    "used near",
                    [hex(x) for x in SETHI.get(a & 0xFFFFFC00, [])][:14],
                )
